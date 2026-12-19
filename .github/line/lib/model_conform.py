#!/usr/bin/env python3
"""model_conform: check the workflows that run the line against the line's model.
No model, no key, no network. lib/model_check.py runs it when given --against.

  read_workflows(folder)                   -> ({file name: workflow}, problems)
  conformance(model, workflows, line_dir)  -> (problems, gaps)

The model says who acts and what each actor holds, runs and writes. The binding,
bindings/github.yaml, says which workflow runs each part and which job is each actor.
This check reads the workflows and says where they do something else:

  bound        every modelled part has a workflow, every actor and gate has a job, and
               every job of a bound workflow is bound
  keys         an agent's job holds one key, its vendor's, and only reads. No other job
               holds a key. Every job says what it may do
  writes       a job's job writes nothing. A gate's job writes to the repository only if
               an outcome publishes a fact, and then it may
  order        a job waits for the job that leaves what it reads
  agents       the job starts the prompt and the vendor the model names, with the caps
               and the tries the model names; the prompt and the result schema exist
  runs         what the model says an agent runs is what the starter script does for its
               vendor, and the script holds the text that shows it
  states       a stage the item enters or advances to has a label, and so has "stuck"
  files        a fact's schema and a rule's script exist, and a gate's job runs the
               script of its rule

A workflow that no part is bound to is a gap while a built stage has no stage file,
and a problem after that. An actor that runs a number of times, and a fork or a join,
are in the model and no workflow has one yet: they are bound like any other, and
what is special to them is listed as a gap and not read.
"""
import json
import os
import re

import yaml

from model_check import listed

AGENT_CALL = re.compile(r"agent\.sh\s+([a-z]+)\s+([a-z-]+/[a-z-]+)")
SECRET = re.compile(r"secrets\.([A-Za-z_][A-Za-z0-9_]*)")
CAPS = (("turns", "AGENT_MAX_TURNS"), ("usd", "AGENT_BUDGET_USD"), ("seconds", "AGENT_TIME_CAP"))
TRIES = "AGENT_TRIES"


def read_workflows(folder):
    """The line's workflows, line-*.yml, of a workflows folder."""
    if not os.path.isdir(folder):
        return {}, [f"{folder}: no such folder"]
    out, problems = {}, []
    for name in sorted(os.listdir(folder)):
        if not (name.startswith("line-") and name.endswith((".yml", ".yaml"))):
            continue
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                data = yaml.safe_load(f)
        except yaml.YAMLError as e:
            problems.append(f"{name}: not YAML: {getattr(e, 'problem', None) or e}")
            continue
        if not isinstance(data, dict) or not isinstance(data.get("jobs"), dict):
            problems.append(f"{name}: has no jobs")
            continue
        out[name] = data
    return out, problems


def secrets_of(job):
    return sorted(set(SECRET.findall(json.dumps(job))) - {"GITHUB_TOKEN"})


def may_write(permissions):
    return sorted(k for k, v in (permissions or {}).items() if v == "write")


def waits_for(jobs, name):
    """Every job the named job waits for, directly or through another."""
    seen, todo = set(), [name]
    while todo:
        needs = jobs.get(todo.pop(), {}).get("needs") or []
        for other in [needs] if isinstance(needs, str) else needs:
            if other not in seen:
                seen.add(other)
                todo.append(other)
    return seen


def number(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def conformance(model, workflows, line_dir):
    """(problems, gaps): where the workflows depart from the model and its github binding."""
    binding, stages, policy = model["bindings"]["github"], model["stages"], model["policy"]
    facts, rules = model["facts"]["facts"], model["rules"]["rules"]
    here, B = (lambda path: os.path.isfile(os.path.join(line_dir, path))), "bindings/github.yaml"
    starter = binding["starter"]
    script = ""
    if here(starter):
        with open(os.path.join(line_dir, starter), encoding="utf-8") as f:
            script = f.read()
    problems, gaps = [], []
    bound_problems, unbound, held, order, started, runs, labels, files = [], [], [], [], [], [], [], []
    if not script:
        bound_problems.append(f"{B}: names the starter {starter}, and the line's folder has no such file")

    def default(name):
        found = re.search(r"\$\{%s:-([^}]+)\}" % name, script)
        return found.group(1) if found else None

    for vendor, v in binding["vendors"].items():
        runs += [f"{B}: {vendor} is said to run {v['runs']}, shown by {text}, and {starter} does not hold that text"
                 for text in v["shown-by"] if script and text not in script]

    parts = {f"{n}/{p['part']}": (n, p) for n, s in stages.items() for p in s["parts"]}
    bound_problems += [f"{B}: binds {at}, and the model has no such part" for at in binding["parts"] if at not in parts]
    used = set()
    for at, (stage, part) in parts.items():
        bound = binding["parts"].get(at)
        if bound is None:
            bound_problems.append(f"{B}: {at} is bound to no workflow")
            continue
        name = bound["workflow"]
        if name not in workflows:
            bound_problems.append(f"{B}: {at} names the workflow {name}, and there is no such workflow")
            continue
        used.add(name)
        workflow, jobs = workflows[name], workflows[name]["jobs"]
        actors, gate = part["actors"], part["gate"]
        elements = {a["name"]: a for a in actors if a["kind"] in ("agent", "job")}
        kinds = {**{n: a["kind"] for n, a in elements.items()}, gate["name"]: "gate"}

        # What is bound to what
        door = bound.get("door")
        if door is not None and door not in jobs:
            bound_problems.append(f"{B}: {at} names the door {door}, and {name} has no such job")
        job_of = {}
        for element in kinds:
            job = bound["jobs"].get(element)
            if job is None:
                bound_problems.append(f"{B}: {at} binds no job to {element}")
            elif job not in jobs:
                bound_problems.append(f"{B}: {at} binds {element} to the job {job}, and {name} has no such job")
            else:
                job_of[element] = job
        bound_problems += [f"{B}: {at} binds {e}, and the part has no actor or gate of that name"
                           for e in bound["jobs"] if e not in kinds]
        claimed = set(bound["jobs"].values()) | ({door} if door else set())
        unbound += [f"{name}: the job {j} is bound to nothing in the model" for j in jobs if j not in claimed]

        # Keys, and what each job may do
        elements_of = {}
        for element, job in job_of.items():
            elements_of.setdefault(job, []).append(element)
        publishes = [(o, e["publish"]) for o, outcome in gate["outcomes"].items()
                     for e in outcome.get("effects", []) if "publish" in e]
        for job in [j for j in jobs if j in claimed]:
            spec = jobs[job]
            permissions = spec["permissions"] if "permissions" in spec else workflow.get("permissions")
            if permissions is None:
                held.append(f"{name}: {job} declares no permissions and the workflow sets none, "
                            "so it would get the repository's default")
            writes, secrets = may_write(permissions), secrets_of(spec)
            mine = [kinds[e] for e in elements_of.get(job, [])]
            agents = [elements[e] for e in elements_of.get(job, []) if kinds[e] == "agent"]
            if agents:
                agent = agents[0]
                vendor = binding["vendors"].get(agent.get("vendor"))
                if writes:
                    held.append(f"{name}: {job} runs an agent, which holds a key, and may write {listed(writes)}; "
                                "an agent's job only reads")
                if "times" in agent:
                    pass
                elif vendor is None:
                    runs.append(f"{B}: no vendor {agent['vendor']}, and {at} has the {agent['vendor']} agent {agent['name']}")
                elif not secrets:
                    held.append(f"{name}: {job} runs a {agent['vendor']} agent and holds no key; it needs {vendor['secret']}")
                elif secrets != [vendor["secret"]]:
                    held.append(f"{name}: {job} runs a {agent['vendor']} agent and holds {listed(secrets)}; "
                                f"an agent's job holds one key, and this one's is {vendor['secret']}")
            else:
                if secrets:
                    held.append(f"{name}: {job} holds {listed(secrets)}, and only an agent's job holds a key")
                if mine and "gate" not in mine and writes:
                    held.append(f"{name}: {job} runs a job and may write {listed(writes)}; "
                                "a job leaves a result, and a gate's job writes")
            if "gate" in mine:
                if "contents" in writes and not publishes:
                    held.append(f"{name}: {job} may write to the repository, and no outcome of the gate publishes a fact")
                elif "contents" not in writes and publishes:
                    held.append(f"{name}: {job} may not write to the repository, "
                                f"and the outcome {publishes[0][0]} publishes {publishes[0][1]}")

        # Order: a job waits for the job that leaves what it reads
        leaver = {a["leaves"]: a["name"] for a in actors if "leaves" in a}
        readers = [(a["name"], a.get("reads", [])) for a in actors] + [(gate["name"], gate["reads"])]
        for reader, reads in readers:
            for fact in reads:
                by = leaver.get(fact)
                if reader in job_of and by in job_of and job_of[by] != job_of[reader] \
                        and job_of[by] not in waits_for(jobs, job_of[reader]):
                    order.append(f"{name}: {job_of[reader]} reads {fact} and does not wait for {job_of[by]}")

        # Agents: what is started, with what caps, and what it runs
        gaps += [f"{at}: {a['name']} runs a number of times, and no check reads that from a workflow yet"
                 for a in actors if "times" in a]
        if isinstance(part["starts-on"].get("advance-from"), list) \
                or any(isinstance(o.get("to"), list) for o in gate["outcomes"].values()):
            gaps.append(f"{at}: forks or joins, and no check reads that from a workflow yet")
        for agent in [a for a in actors if a["kind"] == "agent"]:
            who = agent["name"]
            for key, word in (("prompt", "prompt"), ("result-schema", "result schema")):
                if key in agent and not here(agent[key]):
                    files.append(f"{at}: {who} names the {word} {agent[key]}, and the line's folder has no such file")
            if "times" in agent:
                continue
            vendor = binding["vendors"].get(agent.get("vendor"))
            if vendor is not None and agent.get("runs") != vendor["runs"]:
                runs.append(f"{at}: {who} says it runs {agent.get('runs')}, "
                            f"and {starter} starts a {agent['vendor']} agent with {vendor['runs']}")
            if who not in job_of:
                continue
            job = job_of[who]
            step = next((s for s in jobs[job].get("steps", []) if AGENT_CALL.search(str(s.get("run", "")))), None)
            if step is None:
                started.append(f"{name}: {job} runs an agent and does not start one with {starter}")
                continue
            called_vendor, called = AGENT_CALL.search(step["run"]).groups()
            if called_vendor != agent.get("vendor"):
                started.append(f"{name}: {job} starts a {called_vendor} agent, and the model says {agent.get('vendor')}")
            if (called + ".md", called + ".schema.json") != (agent.get("prompt"), agent.get("result-schema")):
                started.append(f"{name}: {job} starts the agent {called}, and the model names the prompt {agent.get('prompt')} "
                               f"and the result schema {agent.get('result-schema')}")
            env = {**(workflow.get("env") or {}), **(jobs[job].get("env") or {}), **(step.get("env") or {})}
            for word, variable in CAPS:
                if word in agent.get("caps", {}):
                    given = env.get(variable)
                    value, source = (given, "") if given is not None else (default(variable), f", the default of {starter}")
                    if number(value) != float(agent["caps"][word]):
                        started.append(f"{name}: {job} is capped at {value} {word}{source}, and the model says {agent['caps'][word]}")
            if "tries" in agent:
                given = env.get(TRIES)
                value, source = (given, "") if given is not None else (default(TRIES), f", the default of {starter}")
                if number(value) != float(agent["tries"]):
                    started.append(f"{name}: {job} gets {value} tries{source}, and the model says {agent['tries']}")

        # The gate's job runs the script of its rule
        rule = rules.get(gate["rule"])
        if rule is not None and gate["name"] in job_of and rule["script"] not in json.dumps(jobs[job_of[gate["name"]]]):
            files.append(f"{name}: {job_of[gate['name']]} does not run {rule['script']}, the script of its rule {gate['rule']}")

        # States: the labels the item needs
        have = policy.get("labels", {})
        label = lambda s: binding["labels"]["stage"].replace("{stage}", s)  # noqa: E731
        entered = part["enters-when"]["stage"]
        if label(entered) not in have:
            labels.append(f"policy.json: no label {label(entered)}, and {at} is entered at {entered}")
        for outcome in gate["outcomes"].values():
            to = outcome.get("to")
            for ref in to if isinstance(to, list) else [to] if to else []:
                target = ref.split("/")[0]
                if outcome["kind"] == "advance" and target != stage and label(target) not in have:
                    labels.append(f"policy.json: no label {label(target)}, and {at} advances the item to {target}")
            if outcome["kind"] == "stuck" and binding["labels"]["stuck"] not in have:
                labels.append(f"policy.json: no label {binding['labels']['stuck']}, and {at} has an outcome of the kind stuck")

    files += [f"facts.yaml: {f} names the schema {v['schema']}, and the line's folder has no such file"
              for f, v in facts.items() if "schema" in v and not here(v["schema"])]
    files += [f"rules.yaml: {r} names the script {v['script']}, and the line's folder has no such file"
              for r, v in rules.items() if not here(v["script"])]

    # A workflow no part is bound to
    waiting = [s["name"] for s in model["line"]["stages"] if not s.get("proposed") and s["name"] not in stages]
    for name in workflows:
        if name not in used:
            (gaps if waiting else unbound).append(
                f"{name} is bound to nothing in the model" + (" yet" if waiting else ""))
    problems = bound_problems + unbound + held + order + started + runs + labels + files
    return problems, gaps
