#!/usr/bin/env python3
"""model_conform: check the workflows that run the line against the line's model.
No model, no key, no network. lib/model_check.py runs it when given --against.

  read_workflows(folder)                   -> ({file name: workflow}, problems)
  conformance(model, workflows, line_dir)  -> (problems, gaps)
  effects_expected(model, rule, outcome)   -> what the outcome does to the item's labels and owner
  effects_problems(model, rule, outcome, effects) -> where the effects a script wrote depart from that

The model says who acts and what each actor holds, runs and writes. The binding,
bindings/github.yaml, says which workflow runs each part and which job is each actor.
This check reads the workflows and says where they do something else:

  bound        every modelled part has a workflow, every actor and gate has a job, and
               every job of a bound workflow is bound
  keys         an agent's job holds one key, its vendor's, and only reads. No other job
               holds a key. Every job says what it may do
  writes       a job's job writes nothing. A gate's job writes to the repository only if
               an outcome publishes a fact, and then it may
  order        a job waits for the job that leaves what it reads. A job whose actor runs
               only when a check passed waits for the check's job and has a condition on
               its result. So does a job that reads what a session hands over on a signal:
               it waits for the signal's job
  starts       a workflow starts on what its part starts on: the event, as the binding
               says GitHub shows it; a label, when the part takes a signal; another
               workflow, when the part starts on an advance
  signals      a signal a part takes has a job, which holds no key and runs the script
               of the rule that accepts the signal. A call that resumes at another part
               is taken there
  sessions     an assistant runs in no workflow, so it has no job, and no other workflow
               starts its part: the workflow starts on the signal it hands over on. The
               same holds for a person who hands over by hand. An assistant's skill
               exists. The binding names what starts a session, and that script
               holds the skill's name and the script the session runs for the rule
  agents       the job starts the prompt and the vendor the model names, with the caps
               and the tries the model names; the prompt and the result schema exist.
               An agent names the caps the starter puts on its vendor, and no other
  runs         what the model says an agent runs is what the starter script does for its
               vendor, and the script holds the text that shows it
  states       a stage the item enters or advances to has a label, and so have "stuck",
               a return to a person, each role that is called, each signal and each mark,
               set or required to enter. The binding may give a role's call its own label.
               A refused signal needs none: its own label is taken off again
  files        a fact's schema and a rule's scripts exist, and a gate's job runs the
               script of its rule

A workflow that no part is bound to is a gap while a built stage has no stage file or
a stage file says partial, and a problem after that. An actor that runs a number of times, and a fork or a join,
are in the model and no workflow has one yet: they are bound like any other, and
what is special to them is listed as a gap and not read.
"""
import json
import os
import re

import yaml

from model_check import listed, roles_of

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


def effects_expected(model, rule, outcome):
    """What an outcome of a rule does to the item's labels and its owner, from the stage file and
    the binding: {"add", "one-of", "remove", "assign"}. None when the model has no such outcome.

    An advance to another stage swaps the stage label. Stuck, a call and a return to a person by a
    gate's rule each add their label; a call whose role depends on the item's type adds one of
    several. A return to the person who handed over takes their signal's label off. A mark adds its
    label, unless it is the label of the signal the part just took, and an unmark removes it. A
    rule that accepts a signal and is no gate's rule does, when it accepts, what the outcome the
    signal resumes into does, and otherwise nothing; when it refuses, the signal's label goes."""
    binding, stages, policy = model["bindings"]["github"], model["stages"], model["policy"]
    labelled, call_as = binding["labels"], binding["labels"].get("call-as") or {}
    of = lambda kind, name: labelled[kind].replace("{%s}" % kind, name)  # noqa: E731

    def of_outcome(stage, part, name):
        o = part["gate"]["outcomes"].get(name)
        if o is None:
            return None
        handed = {a["for"]: a["hands-over-on"] for a in part["actors"]
                  if a["kind"] in ("assistant", "person") and "for" in a and "hands-over-on" in a}
        taken = {of("signal", s) for s in list(handed.values()) + [part["starts-on"].get("signal")] if s}
        add, one_of, remove, to = [], [], [], o.get("to")
        if o["kind"] == "advance":
            targets = {ref.split("/")[0] for ref in (to if isinstance(to, list) else [to] if to else [])} - {stage}
            add += [of("stage", t) for t in targets]
            remove += [of("stage", stage)] if targets else []
        elif o["kind"] == "stuck":
            add.append(labelled["stuck"])
        elif o["kind"] == "call":
            labels = [call_as.get(r) or labelled["call"].replace("{role}", r) for r in roles_of(o.get("role", ""), policy)]
            add, one_of = (labels, []) if len(labels) == 1 else ([], labels)
        elif o["kind"] == "return" and isinstance(to, str) and to not in {a["name"] for a in part["actors"]}:
            if to in handed:
                remove.append(of("signal", handed[to]))
            else:
                add.append(labelled["return"])
        for effect in o.get("effects", []):
            if "mark" in effect and of("mark", effect["mark"]) not in taken:
                add.append(of("mark", effect["mark"]))
            if "unmark" in effect:
                remove.append(of("mark", effect["unmark"]))
        return {"add": sorted(add), "one-of": sorted(one_of), "remove": sorted(remove),
                "assign": any(e.get("assign-owner") for e in o.get("effects", []))}

    parts = [(n, p) for n, s in stages.items() for p in s["parts"]]
    for stage, part in parts:
        if part["gate"]["rule"] == rule:
            return of_outcome(stage, part, outcome)
    signals = [n for n, s in model["item"]["signals"].items() if s["check"] == rule]
    if not signals or outcome not in ("accepted", "refused"):
        return None
    if outcome == "refused":
        return {"add": [], "one-of": [], "remove": [of("signal", signals[0])], "assign": False}
    for stage, part in parts:
        for o in part["gate"]["outcomes"].values():
            resume = o.get("resume", {})
            if o["kind"] == "call" and resume.get("signal") in signals and "then" in resume:
                return of_outcome(stage, part, resume["then"])
    return {"add": [], "one-of": [], "remove": [], "assign": False}


def effects_problems(model, rule, outcome, effects):
    """Where the effects a rule's script wrote for an outcome depart from what the model expects.

    The labels added are exactly the expected ones. The script may remove more labels than the
    model says, since it clears states the item may have been in, and it removes the ones the
    model names. It assigns an owner when, and only when, the outcome has assign-owner."""
    want = effects_expected(model, rule, outcome)
    if want is None:
        return [f"the model has no outcome {outcome} of the rule {rule}"]
    out, said, add = [], f"the outcome {outcome}", list(effects.get("add", []))
    strange = [l for l in add if l not in want["add"] and l not in want["one-of"]]
    picked = [l for l in add if l in want["one-of"]]
    wanted = " and ".join(([listed(want["add"])] if want["add"] else [])
                          + (["one of " + listed(want["one-of"])] if want["one-of"] else [])) or "nothing"
    if strange or sorted(set(add) - set(picked)) != want["add"] or len(picked) != (1 if want["one-of"] else 0):
        out.append(f"{said} adds {listed(strange or add)}, and the model says it adds {wanted}")
    missing = [l for l in want["remove"] if l not in effects.get("remove", [])]
    if missing:
        out.append(f"{said} does not remove {listed(missing)}, and the model says it does")
    if effects.get("assign") and not want["assign"]:
        out.append(f"{said} assigns an owner, and the model's outcome has no assign-owner")
    if not effects.get("assign") and want["assign"]:
        out.append(f"{said} assigns no owner, and the model's outcome has assign-owner")
    return out


def conformance(model, workflows, line_dir):
    """(problems, gaps): where the workflows depart from the model and its github binding."""
    binding, stages, policy = model["bindings"]["github"], model["stages"], model["policy"]
    facts, rules, signals_of_item = model["facts"]["facts"], model["rules"]["rules"], model["item"]["signals"]
    triggers, labelled = binding["triggers"], binding["labels"]
    here, B = (lambda path: os.path.isfile(os.path.join(line_dir, path))), "bindings/github.yaml"
    starter = binding["starter"]
    script = ""
    if here(starter):
        with open(os.path.join(line_dir, starter), encoding="utf-8") as f:
            script = f.read()
    problems, gaps = [], []
    bound_problems, unbound, held, order, starts, started, runs, labels, files = [], [], [], [], [], [], [], [], []
    if not script:
        bound_problems.append(f"{B}: names the starter {starter}, and the line's folder has no such file")
    session, session_text = binding.get("session-starter"), ""
    if session is not None and here(session):
        with open(os.path.join(line_dir, session), encoding="utf-8") as f:
            session_text = f.read()
    elif session is not None:
        bound_problems.append(f"{B}: names the session starter {session}, and the line's folder has no such file")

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
        assistants = [a for a in actors if a["kind"] == "assistant"]
        handing = [a for a in actors if a["kind"] in ("assistant", "person")]
        attended = {a["name"]: "an assistant" if a["kind"] == "assistant" else "a person" for a in handing}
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
        bound_problems += [f"{B}: {at} binds {e} to a job, and {attended[e]} runs in no workflow" if e in attended
                           else f"{B}: {at} binds {e}, and the part has no actor or gate of that name"
                           for e in bound["jobs"] if e not in kinds]
        if session is None:
            bound_problems += [f"{B}: names no session starter, and {at} has the assistant {a['name']}" for a in assistants]
        taken = [o["resume"]["signal"] for o in gate["outcomes"].values()
                 if o["kind"] == "call" and "resume" in o and "at" not in o["resume"]]
        taken += [a["hands-over-on"] for a in handing if "hands-over-on" in a]
        taken = list(dict.fromkeys(taken + [s for s in [part["starts-on"].get("signal")] if s]))
        job_of_signal = {}
        for signal in taken:
            job = (bound.get("signals") or {}).get(signal)
            if job is None:
                bound_problems.append(f"{B}: {at} binds no job to the signal {signal}")
            elif job not in jobs:
                bound_problems.append(f"{B}: {at} binds the signal {signal} to the job {job}, and {name} has no such job")
            else:
                job_of_signal[signal] = job
        claimed = set(bound["jobs"].values()) | set((bound.get("signals") or {}).values()) | ({door} if door else set())

        # What starts the workflow
        on = workflow.get(True) or workflow.get("on") or {}
        on = on if isinstance(on, dict) else {}

        def starts_on(trigger):
            return trigger["activity"] in ((on.get(trigger["on-event"]) or {}).get("types") or [])

        event, source = part["starts-on"].get("event"), part["starts-on"].get("advance-from")
        if event is not None and event not in triggers["event"]:
            bound_problems.append(f"{B}: no trigger for the event {event}, and {at} starts on it")
        elif event is not None and not starts_on(triggers["event"][event]):
            trigger = triggers["event"][event]
            starts.append(f"{name}: does not start on {trigger['on-event']} {trigger['activity']}, and {at} starts on the event {event}")
        if not starts_on(triggers["signal"]):
            starts += [f"{name}: does not start on {triggers['signal']['on-event']} {triggers['signal']['activity']}, "
                       f"and {at} takes the signal {signal}" for signal in taken]
        # An attended part waits for its person: the workflow starts on their signal.
        if source is not None and not handing and triggers["advance"] not in on:
            starts.append(f"{name}: cannot be started by another workflow, and {at} starts on an advance from "
                          + listed(source if isinstance(source, list) else [source]))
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

        # A job that reads what a session hands over waits for the signal's job, on its result
        for assistant in handing:
            signal, fact = assistant.get("hands-over-on"), assistant.get("leaves")
            taker = job_of_signal.get(signal)
            for reader, reads in readers:
                if fact in reads and reader in job_of and taker is not None and job_of[reader] != taker:
                    mine = job_of[reader]
                    said = f"{name}: {mine} reads {fact}, which is handed over on the signal {signal}"
                    if taker not in waits_for(jobs, mine):
                        order.append(f"{said}, and does not wait for {taker}")
                    elif f"needs.{taker}.outputs.passed" not in str(jobs[mine].get("if", "")):
                        order.append(f"{said}, and its job has no condition on needs.{taker}.outputs.passed")

        # An actor that runs only when a check passed waits for the check's job, on its result
        for actor in actors:
            for need in actor.get("requires-passed", []):
                if actor["name"] in job_of and need in job_of:
                    mine, theirs = job_of[actor["name"]], job_of[need]
                    said = f"{name}: {mine} runs only when {need} passed"
                    if theirs not in waits_for(jobs, mine):
                        order.append(f"{said}, and does not wait for it")
                    elif f"needs.{theirs}.outputs.passed" not in str(jobs[mine].get("if", "")):
                        order.append(f"{said}, and its job has no condition on needs.{theirs}.outputs.passed")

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
            if vendor is not None:
                missing = [c for c in vendor["caps"] if c not in agent.get("caps", {})]
                extra = [c for c in agent.get("caps", {}) if c not in vendor["caps"]]
                capped = f"{starter} caps a {agent['vendor']} agent on {listed(vendor['caps'])}"
                if missing:
                    started.append(f"{at}: {who} names no cap on {listed(missing)}, and {capped}")
                if extra:
                    started.append(f"{at}: {who} names a cap on {listed(extra)}, and {capped} alone")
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

        # An assistant: its skill, and what the session starter puts in the session
        for assistant in assistants:
            who, skill = assistant["name"], assistant.get("skill")
            if skill is not None and not here(skill + "/SKILL.md"):
                files.append(f"{at}: {who} names the skill {skill}, and the line's folder has no {skill}/SKILL.md")
            if skill is not None and session_text and os.path.basename(skill) not in session_text:
                files.append(f"{at}: {who} names the skill {skill}, and {session} does not hold {os.path.basename(skill)}")
            check = signals_of_item.get(assistant.get("hands-over-on"), {}).get("check")
            runs_in_session = rules.get(check, {}).get("in-session")
            if runs_in_session and session_text and runs_in_session not in session_text:
                files.append(f"{at}: the session of {who} runs {runs_in_session}, and {session} does not hold that text")

        # The gate's job runs the script of its rule
        rule = rules.get(gate["rule"])
        if rule is not None and gate["name"] in job_of and rule["script"] not in json.dumps(jobs[job_of[gate["name"]]]):
            files.append(f"{name}: {job_of[gate['name']]} does not run {rule['script']}, the script of its rule {gate['rule']}")

        # The job of a signal runs the script of the rule that accepts it
        for signal, job in job_of_signal.items():
            check = signals_of_item.get(signal, {}).get("check")
            if check in rules and rules[check]["script"] not in json.dumps(jobs[job]):
                files.append(f"{name}: {job} does not run {rules[check]['script']}, "
                             f"the script of the rule {check} that accepts the signal {signal}")

        # States: the labels the item needs
        have = policy.get("labels", {})
        label = lambda s: labelled["stage"].replace("{stage}", s)  # noqa: E731
        entered = part["enters-when"]["stage"]
        if label(entered) not in have:
            labels.append(f"policy.json: no label {label(entered)}, and {at} is entered at {entered}")
        for mark in part["enters-when"].get("marked", []):
            if labelled["mark"].replace("{mark}", mark) not in have:
                labels.append(f"policy.json: no label {labelled['mark'].replace('{mark}', mark)}, "
                              f"and {at} is entered by an item marked {mark}")
        for outcome in gate["outcomes"].values():
            to = outcome.get("to")
            for ref in to if isinstance(to, list) else [to] if to else []:
                target = ref.split("/")[0]
                if outcome["kind"] == "advance" and target != stage and label(target) not in have:
                    labels.append(f"policy.json: no label {label(target)}, and {at} advances the item to {target}")
            if outcome["kind"] == "stuck" and labelled["stuck"] not in have:
                labels.append(f"policy.json: no label {labelled['stuck']}, and {at} has an outcome of the kind stuck")
            if outcome["kind"] == "return" and isinstance(to, str) and to not in {a["name"] for a in actors} \
                    and to not in {a.get("for") for a in handing} and labelled["return"] not in have:
                labels.append(f"policy.json: no label {labelled['return']}, and {at} returns the item to a person")
            if outcome["kind"] == "call" and "role" in outcome:
                for role in roles_of(outcome["role"], policy):
                    called = (labelled.get("call-as") or {}).get(role) or labelled["call"].replace("{role}", role)
                    if called not in have:
                        labels.append(f"policy.json: no label {called}, and {at} calls {role}")
            for effect in outcome.get("effects", []):
                if "mark" in effect and labelled["mark"].replace("{mark}", effect["mark"]) not in have:
                    labels.append(f"policy.json: no label {labelled['mark'].replace('{mark}', effect['mark'])}, "
                                  f"and {at} marks the item {effect['mark']}")
        for signal in taken:
            if labelled["signal"].replace("{signal}", signal) not in have:
                labels.append(f"policy.json: no label {labelled['signal'].replace('{signal}', signal)}, "
                              f"and {at} takes the signal {signal}")

    files += [f"facts.yaml: {f} names the schema {v['schema']}, and the line's folder has no such file"
              for f, v in facts.items() if "schema" in v and not here(v["schema"])]
    files += [f"rules.yaml: {r} names the script {v['script']}, and the line's folder has no such file"
              for r, v in rules.items() if not here(v["script"])]
    files += [f"rules.yaml: {r} names the script {v['in-session']} for the session, and the line's folder has no such file"
              for r, v in rules.items() if "in-session" in v and not here(v["in-session"])]

    # A workflow no part is bound to
    waiting = [s["name"] for s in model["line"]["stages"] if not s.get("proposed") and s["name"] not in stages]
    waiting += [n for n, s in stages.items() if s.get("partial")]
    for name in workflows:
        if name not in used:
            (gaps if waiting else unbound).append(
                f"{name} is bound to nothing in the model" + (" yet" if waiting else ""))
    problems = bound_problems + unbound + held + order + starts + started + runs + labels + files
    return problems, gaps
