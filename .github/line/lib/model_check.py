#!/usr/bin/env python3
"""model_check: check the line's model. No model, no key, no network.

  model_check.py <model dir> [--against <workflows dir>]

Reads the model with lib/model_load.py, then checks that it is consistent with
itself. With --against, it then checks the workflows that run the line against the
model: lib/model_conform.py says how. Prints each problem on a line and exits 1 if
there is one. Otherwise it exits 0. A part whose evidence says built, with no run,
is listed, and so is what is not modelled yet. Neither is a problem.

Consistent means:

  the line     a stage is named once; a stage file belongs to a stage the line names,
               and a proposed stage has none; a stage names a part once. A part that
               is named and missing is a problem, unless its stage file says partial
  a stage      says what it requires and what it provides. Its parts read from earlier
               stages no more than the facts it requires, and each of those is provided
               by an earlier stage. Its actors leave every fact it provides, and may
               leave more: what is not provided is the stage's own. It provides every
               advance out of it and has every advance it provides, and the stage an
               advance goes to starts on it. A part entered by an item that has an
               owner, or a mark, comes after an outcome that assigns or sets it
  a part       starts on one thing, an advance from a stage the line names, an event
               or a signal of item.yaml; is entered at a stage the line names, by an
               item that has fields and marks of item.yaml and that a group of
               people.json filed. Its evidence names a run when it says the part ran,
               and none otherwise
  people       a return goes to an actor of its part, with a round limit, or to a role.
               A call names a role and the signal that resumes the item, one way: into
               an outcome of its gate that advances, or at a part where a person or
               an assistant hands over on that signal and whose gate sends the item back. The role
               called is the role that may give the signal. A
               role is the item's, the policy's, or a place in the policy picked by the
               item's type. Every signal has a rule that accepts it, which returns
               accepted and refused, and a part that uses it. A mark is one item.yaml has
  side by side an advance may fork to several parts, and a part may join several: a
               fork and its join name two or more parts of their own stage, each once.
               Parts side by side publish different facts, and none reads what another
               of them leaves
  several runs an actor may run a number of times, named as a place in the policy: a
               count, or a table of counts by tier or by type that covers every one.
               It then leaves a list, a fact marked many. An agent that runs several
               times names one vendor, or variants: a vendor for each run, and no
               fewer variants than its largest count
  facts        every fact read or left is in facts.yaml, and every fact there is read
               or left; one actor leaves a fact; a fact is left before it is read, by
               an actor of the same part or of an earlier one; no actor reads what it
               leaves, and no two wait for each other; nobody leaves the item
  checks       an actor may run only when a check passed: the check is a job of its
               part, and waiting for it counts as waiting
  gates        a gate's rule is in rules.yaml, and every rule there has a gate; the
               gate reads what its rule reads and has the outcomes its rule returns,
               and beside them only an outcome a call resumes into. An outcome that
               assigns an owner is one the rule cannot return: a person's signal
               reaches it, and that person is the owner. A rule's script prints
               outcome=<name>; a rule whose script prints something else says what it
               prints for each outcome it returns, each once
  outcomes     a part can advance; an advance names a stage of the line; a return
               names an actor of its part and a round limit, which is a place in
               policy.json that holds a whole number; an effect names a fact
  actors       an actor is named once in its part. An agent holds a key: it says its
               vendor, at least one cap, tries, prompt, result schema and what it leaves, it runs
               none or sandbox, and it writes nothing. A job calls no model: it runs
               on the host, says what it leaves, and has nothing of an agent's.
  attended     an assistant works for a person, on their computer, with their key: it
               says the role it acts for, its skill, the paths it may write, what it
               leaves and the signal it hands over on, and has nothing of an agent's.
               The role it acts for gives that signal, and the rule that accepts the
               signal names a script for the session, so the check runs in both places.
               A person may also leave a fact by hand, with no assistant: they say
               their role, what they leave and the signal they hand over on, give that
               signal themselves, and have nothing of an agent's or an assistant's

A stage the line calls built that has no stage file yet is a gap. So is a fact that
nobody leaves while a stage before its reader is not modelled, a stage file that says
partial, and a part of such a stage that is named and not described yet.
"""
import os
import re
import sys

import model_load

AGENT_NEEDS = ("vendor", "runs", "caps", "tries", "prompt", "result-schema", "leaves")
AGENT_ONLY = ("vendor", "variants", "caps", "tries", "prompt", "result-schema")
WRITES = ("may-write",)
ASSISTANT_NEEDS = ("for", "skill", "may-write", "leaves", "hands-over-on")
ASSISTANT_ONLY = ("for", "skill", "hands-over-on")
PERSON_NEEDS = ("for", "leaves", "hands-over-on")
STARTS = ("advance-from", "event", "signal")


def listed(words):
    """a; a and b; a, b and c."""
    words = list(words)
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1] if words else "nothing"


def twice(names):
    """The names that come more than once, each once, in order."""
    return [n for i, n in enumerate(names) if names.count(n) > 1 and names.index(n) == i]


def in_policy(policy, place):
    """The value at policy.a.b, or None."""
    value = policy
    for key in place.split(".")[1:]:
        if not isinstance(value, dict) or key not in value:
            return None
        value = value[key]
    return value


def outcome_printed(rule, word):
    """The outcome of a rule that its script means by the first word it prints, or None.

    A script prints outcome=<name>. A rule whose script prints something else says so
    under prints, as "passed=yes": accepted."""
    if "prints" in rule:
        return rule["prints"].get(word)
    return word[len("outcome="):] if word.startswith("outcome=") else None


def actor_problems(at, actor):
    name, kind, out = actor["name"], actor["kind"], []
    if kind == "agent":
        out += [f"{at}: {name} is an agent and has no {k}" for k in AGENT_NEEDS
                if k not in actor and not (k == "vendor" and "variants" in actor)]
        if "vendor" in actor and "variants" in actor:
            out.append(f"{at}: {name} names a vendor and variants; it names one or the other")
        if "variants" in actor and "times" not in actor:
            out.append(f"{at}: {name} has variants and runs once; variants are for an actor with times")
        if actor.get("caps") == {}:
            out.append(f"{at}: {name} is an agent and has no cap")
        if actor.get("runs") == "host":
            out.append(f"{at}: {name} is an agent and holds a key, so it runs none or sandbox; it says host")
        out += [f"{at}: {name} is an agent and writes nothing; it has {k}" for k in WRITES if k in actor]
    elif kind == "job":
        out += [f"{at}: {name} is a job and has no {k}" for k in ("runs", "leaves") if k not in actor]
        out += [f"{at}: {name} is a job and calls no model; it has {k}" for k in AGENT_ONLY + WRITES if k in actor]
        if actor.get("runs", "host") != "host":
            out.append(f"{at}: {name} is a job, and a job runs on the host; it says {actor['runs']}")
    elif kind == "assistant":
        out += [f"{at}: {name} is an assistant and has no {k}" for k in ASSISTANT_NEEDS if k not in actor]
        if actor.get("may-write") == []:
            out.append(f"{at}: {name} is an assistant and names no path it may write")
        out += [f"{at}: {name} is an assistant, on its person's computer with their own key; it has {k}"
                for k in AGENT_ONLY + ("runs", "times") if k in actor]
    elif kind == "person":
        out += [f"{at}: {name} is a person and has no {k}" for k in PERSON_NEEDS if k not in actor]
        out += [f"{at}: {name} is a person and acts by hand; it has {k}"
                for k in AGENT_ONLY + ("runs", "times", "skill") + WRITES if k in actor]
    if kind in ("agent", "job"):
        out += [f"{at}: {name} is {'an agent' if kind == 'agent' else 'a job'}; "
                + ("only an assistant has skill" if k == "skill" else f"only a person or an assistant has {k}")
                for k in ASSISTANT_ONLY if k in actor]
    return out


def role_problems(ref, item, policy):
    """Why <ref> names no role, each reason starting with the reference; [] when it names one.

    A role is one of the item's (requester, owner), one of the policy's, or a place in the
    policy picked by the item's type, as policy.types.{type}.admitted-by: then the place
    holds a role for every type."""
    roles = set(item["roles"]) | set(policy.get("roles", {}))
    if not ref.startswith("policy."):
        return [] if ref in roles else [f"{ref}, which is no role of the item or the policy"]
    fields = re.findall(r"\{([^}]*)\}", ref)
    if fields and fields[0] not in item["fields"]:
        return [f"{ref}, and item.yaml has no field {fields[0]}"]
    if fields != ["type"]:
        return [f"{ref}; a role in the policy is picked by the item's type, as policy.types.{{type}}.admitted-by"]
    out = []
    for kind in policy.get("types", {}):
        value = in_policy(policy, ref.replace("{type}", kind))
        if value is None:
            out.append(f"{ref}, which policy.json does not have for the type {kind}")
        elif value not in roles:
            out.append(f"{ref}, which is {value} for the type {kind}, and that is no role")
    return out


def roles_of(ref, policy):
    """The roles a role reference can name: itself, or each role the policy holds at that place for a type."""
    if not ref.startswith("policy."):
        return [ref]
    found = [in_policy(policy, ref.replace("{type}", kind)) for kind in policy.get("types", {})]
    return list(dict.fromkeys(v for v in found if isinstance(v, str)))


def whole(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def times_problems(at, actor, policy):
    """How often an actor runs: a place in the policy that holds a count, or a table of counts by tier or by type."""
    place = actor["times"]
    the = f"{at}: {actor['name']} runs {place} times"
    if not place.startswith("policy."):
        return [f"{the}; name a place in the policy, as policy.review.reviewers"]
    value = in_policy(policy, place)
    if value is None:
        return [f"{the}, which policy.json does not have"]
    if not isinstance(value, dict):
        return [] if whole(value) else [f"{the}, which is not a whole number of 0 or more in policy.json"]
    by, counts = value.get("by"), {k: v for k, v in value.items() if k != "by"}
    if by is None:
        return [f'{the}, a table with no "by" to say which field of the item picks the count']
    if by not in ("tier", "type"):
        return [f"{the}, a table by {by}; a count is picked by tier or by type"]
    known = policy.get(by + "s")
    if not known:
        return [f"{the}, a table by {by}, and policy.json names no {by}s"]
    out = [f"{the}, a table with no count for the {by} {k}" for k in known if k not in counts]
    out += [f"{the}, a table with a count for {k}, which is no {by} in policy.json" for k in counts if k not in known]
    out += [f"{the}, a table whose count for {k} is not a whole number of 0 or more"
            for k, v in counts.items() if k in known and not whole(v)]
    if not out and not any(counts.values()):
        out.append(f"{the}, a table that is 0 for every {by}, so it never runs")
    return out


def variant_problems(at, actor, policy):
    """Every run has a variant of its own: the largest count is no more than the variants named."""
    value = in_policy(policy, actor["times"]) if actor["times"].startswith("policy.") else None
    counts = [v for k, v in value.items() if k != "by"] if isinstance(value, dict) else [value]
    most = max([c for c in counts if whole(c)], default=0)
    if most > len(actor["variants"]):
        return [f"{at}: {actor['name']} runs up to {most} times and names {len(actor['variants'])} variants; "
                "it names a variant for every run"]
    return []


def several(value):
    """The parts a fork or a join names, when it names a list."""
    return list(dict.fromkeys(value)) if isinstance(value, list) else []


def circles(actors, leaver):
    """Groups of actors of one part that wait for each other: each reads what another of the group leaves."""
    waits = {a["name"]: {leaver[f] for f in a.get("reads", []) if f in leaver and leaver[f] != a["name"]}
             | {n for n in a.get("requires-passed", []) if n != a["name"]} for a in actors}
    out, done = [], set()
    for start in waits:
        path = [start]

        def walk(name):
            for other in sorted(waits.get(name, ())):
                if other == start:
                    return True
                if other not in path:
                    path.append(other)
                    if walk(other):
                        return True
                    path.pop()
            return False

        if start not in done and walk(start):
            done.update(path)
            out.append(sorted(path))
    return out


def consistency(model):
    """(problems, gaps) of a model that model_load.load_model read."""
    line, facts, rules = model["line"], model["facts"]["facts"], model["rules"]["rules"]
    stages, policy, item, people = model["stages"], model["policy"], model["item"], model["people"]
    problems, gaps, used_signals = [], [], set()
    names = [s["name"] for s in line["stages"]]
    proposed = {s["name"] for s in line["stages"] if s.get("proposed")}

    # The line and its stage files
    problems += [f"line.yaml: the stage {n} is named twice" for n in twice(names)]
    for name in stages:
        if name not in names:
            problems.append(f"stages/{name}.yaml: line.yaml names no stage {name}")
        elif name in proposed:
            problems.append(f"line.yaml: {name} is marked proposed and has a stage file")
    missing = [n for n in names if n not in proposed and n not in stages]
    gaps += [f"{n} is built and has no stage file yet" for n in missing]
    partial = {n for n, s in stages.items() if s.get("partial")}
    gaps += [f"{n} is modelled in part: its stage file says partial" for n in stages if n in partial]

    # The parts in the order the line runs them, and who leaves each fact
    parts = [(n, p) for n in dict.fromkeys(names) if n in stages for p in stages[n]["parts"]]
    parts += [(n, p) for n in stages if n not in names for p in stages[n]["parts"]]
    left, used_facts, used_rules = {}, set(), set()
    for index, (stage, part) in enumerate(parts):
        for actor in part["actors"]:
            fact = actor.get("leaves")
            if fact is not None:
                left.setdefault(fact, []).append((actor["name"], f"{stage}/{part['part']}", index))
    for fact, by in left.items():
        if len(by) > 1 and fact != "item":
            problems.append(f"the fact {fact} is left twice: " + " and ".join(f"by {a} ({w})" for a, w, _ in by))

    for stage in stages:
        problems += [f"{stage}: two parts are named {n}" for n in twice([p["part"] for p in stages[stage]["parts"]])]

    # Parts that run side by side: the parts a fork goes to, and the parts a join waits for
    known = {f"{n}/{p['part']}" for n, p in parts}
    part_at = {f"{n}/{p['part']}": p for n, p in parts}
    groups = []
    for stage, part in parts:
        named = [several(part["starts-on"].get("advance-from"))]
        named += [several(o.get("to")) for o in part["gate"]["outcomes"].values() if o["kind"] == "advance"]
        groups += [g for g in ([r for r in group if r in known] for group in named) if len(g) > 1 and g not in groups]
    beside = {}
    for group in groups:
        for ref in group:
            beside.setdefault(ref, set()).update(r for r in group if r != ref)

    def absent(ref, said):
        """A reference stage/part to a modelled stage that has no such part: a gap while
        the stage file says partial, and a problem otherwise."""
        stage_of, _, part_of = ref.partition("/")
        if not part_of or stage_of not in stages or ref in known:
            return
        if stage_of in partial:
            gaps.append(f"{said}, a part that is not modelled yet")
        else:
            problems.append(f"{said}, and {stage_of} has no such part")

    for index, (stage, part) in enumerate(parts):
        at = f"{stage}/{part['part']}"
        actors, gate = part["actors"], part["gate"]
        here = {a["name"] for a in actors}

        # Its evidence
        evidence = part.get("evidence", {})
        if evidence.get("status") == "ran" and "run" not in evidence:
            problems.append(f"{at}: its evidence says it ran and names no run")
        elif "run" in evidence and evidence.get("status") != "ran":
            problems.append(f"{at}: its evidence names a run and says {evidence['status']}; a part that ran says ran")

        # How the part starts
        starts = [k for k in STARTS if k in part["starts-on"]]
        if len(starts) != 1:
            problems.append(f"{at}: starts on nothing" if not starts
                            else f"{at}: starts on {listed(starts)}; a part starts on one thing")
        source = part["starts-on"].get("advance-from")
        if isinstance(source, list):
            if len(source) < 2:
                problems.append(f"{at}: joins one part; name it without a list")
            problems += [f"{at}: joins {r} twice" for r in twice(source)]
            for ref in several(source):
                if "/" not in ref:
                    problems.append(f"{at}: joins {ref}, which is a stage; a join names parts of its own stage")
                elif ref.split("/")[0] != stage:
                    problems.append(f"{at}: joins {ref}, which is in another stage; a fork and its join sit in one stage")
                else:
                    absent(ref, f"{at}: starts on an advance from {ref}")
        elif source is not None and source.split("/")[0] not in names:
            problems.append(f"{at}: starts on an advance from {source}, and line.yaml names no such stage")
        elif source is not None:
            absent(source, f"{at}: starts on an advance from {source}")
        if part["enters-when"]["stage"] not in names:
            problems.append(f"{at}: is entered at the stage {part['enters-when']['stage']}, and line.yaml names no such stage")
        event, signal = part["starts-on"].get("event"), part["starts-on"].get("signal")
        if event is not None and event not in item["events"]:
            problems.append(f"{at}: starts on the event {event}, and item.yaml has no such event")
        if signal is not None:
            used_signals.add(signal)
            if signal not in item["signals"]:
                problems.append(f"{at}: starts on the signal {signal}, and item.yaml has no such signal")
        group = part["enters-when"].get("filed-by")
        if group is not None and group not in people:
            problems.append(f"{at}: is entered by an item that {group} filed, and people.json has no such group")
        problems += [f"{at}: is entered by an item that has {f}, and item.yaml has no such field"
                     for f in part["enters-when"].get("has", []) if f not in item["fields"]]
        problems += [f"{at}: is entered by an item marked {m}, and item.yaml has no such mark"
                     for m in part["enters-when"].get("marked", []) if m not in item["marks"]]

        # Actors
        problems += [f"{at}: two actors are named {n}" for n in twice([a["name"] for a in actors])]
        for actor in actors:
            problems += actor_problems(at, actor)
            if "times" in actor:
                found = times_problems(at, actor, policy)
                problems += found or (variant_problems(at, actor, policy) if "variants" in actor and actor["kind"] == "agent" else [])
            for need in actor.get("requires-passed", []):
                other = next((a for a in actors if a["name"] == need), None)
                if need == actor["name"]:
                    problems.append(f"{at}: {need} runs only when it passed itself")
                elif other is None:
                    problems.append(f"{at}: {actor['name']} runs only when {need} passed, and the part has no such actor")
                elif other["kind"] != "job":
                    problems.append(f"{at}: {actor['name']} runs only when {need} passed, and {need} is "
                                    f"{'a person' if other['kind'] == 'person' else 'an ' + other['kind']}; a check is a job")
            if actor["kind"] in ("assistant", "person"):
                who, signal = actor.get("for"), actor.get("hands-over-on")
                if who is not None:
                    problems += [f"{at}: {actor['name']} acts for {reason}" for reason in role_problems(who, item, policy)]
                if signal is not None:
                    used_signals.add(signal)
                    given = item["signals"].get(signal)
                    if given is None:
                        problems.append(f"{at}: {actor['name']} hands over on the signal {signal}, and item.yaml has no such signal")
                    else:
                        if who is not None and given["by"] != who:
                            problems.append(f"{at}: {actor['name']} acts for {who}, and the signal {signal} is given by {given['by']}")
                        if actor["kind"] == "assistant" and given["check"] in rules and "in-session" not in rules[given["check"]]:
                            problems.append(f"{at}: {actor['name']} hands over on the signal {signal}, and the rule "
                                            f"{given['check']} that accepts it names no script for the session")

        # Facts: left, then read
        before = [n for n in names[:names.index(stage)] if n in missing] if stage in names else []
        leaver = {f: by[0][0] for f, by in left.items() if any(i == index for _, _, i in by)}
        for actor in actors:
            fact = actor.get("leaves")
            if fact == "item":
                problems.append(f"{at}: {actor['name']} leaves item, and no actor leaves the item")
            elif fact is not None and fact not in facts:
                problems.append(f"{at}: {actor['name']} leaves {fact}, and facts.yaml has no such fact")
            elif fact is not None and "times" in actor and not facts[fact].get("many"):
                problems.append(f"{at}: {actor['name']} runs a number of times and leaves {fact}, "
                                "which facts.yaml does not mark as many")
            elif fact is not None and "times" not in actor and facts[fact].get("many"):
                problems.append(f"{at}: {actor['name']} runs once and leaves {fact}, which facts.yaml marks as many")
            used_facts.add(fact)
        readers = [(a["name"], a.get("reads", [])) for a in actors] + [(gate["name"], gate["reads"])]
        for reader, reads in readers:
            for fact in reads:
                used_facts.add(fact)
                by = left.get(fact, [])
                if fact not in facts:
                    problems.append(f"{at}: {reader} reads {fact}, and facts.yaml has no such fact")
                elif fact == "item":
                    continue
                elif any(a == reader and i == index for a, _, i in by):
                    problems.append(f"{at}: {reader} reads {fact}, which it leaves itself")
                elif by and by[0][1] in beside.get(at, ()):
                    problems.append(f"{at}: {reader} reads {fact}, which {by[0][0]} leaves in {by[0][1]}, "
                                    "and the two parts run side by side")
                elif not by and before:
                    gaps.append(f"{at}: {reader} reads {fact}, which no actor leaves yet; "
                                f"{listed(before)} {'is' if len(before) == 1 else 'are'} not modelled")
                elif not by:
                    problems.append(f"{at}: {reader} reads {fact}, which no actor leaves")
                elif all(i > index for _, _, i in by):
                    problems.append(f"{at}: {reader} reads {fact}, which is left later, by {by[0][0]} ({by[0][1]})")
        for group in circles(actors, leaver):
            problems.append(f"{at}: {group[0]} and {group[1]} each wait for what the other leaves" if len(group) == 2
                            else f"{at}: {listed(group)} wait for each other in a circle")

        # The gate and its rule
        rule = rules.get(gate["rule"])
        used_rules.add(gate["rule"])
        outcomes = gate["outcomes"]
        if rule is None:
            problems.append(f"{at}: {gate['name']} uses the rule {gate['rule']}, and rules.yaml has no such rule")
        else:
            if set(gate["reads"]) != set(rule["reads"]):
                problems.append(f"{at}: {gate['name']} reads {listed(gate['reads'])}, "
                                f"and its rule {gate['rule']} reads {listed(rule['reads'])}")
            resumed = {o["resume"]["then"] for o in outcomes.values()
                       if o["kind"] == "call" and "then" in o.get("resume", {})}
            extra = [o for o in outcomes if o not in rule["returns"] and o not in resumed]
            if not set(rule["returns"]) <= set(outcomes):
                problems.append(f"{at}: {gate['name']} has the outcomes {listed(outcomes)}, "
                                f"and its rule {gate['rule']} returns {listed(rule['returns'])}")
            elif extra:
                problems.append(f"{at}: {gate['name']} has the outcome{'s' if len(extra) > 1 else ''} {listed(extra)}, "
                                f"which its rule {gate['rule']} does not return and no call resumes into")
            problems += [f"{at}: the outcome {o} assigns an owner, and the rule {gate['rule']} can return it with no person; "
                         "the owner is the person who gave the signal"
                         for o, outcome in outcomes.items()
                         if o in rule["returns"] and any("assign-owner" in e for e in outcome.get("effects", []))]

        # Outcomes
        if not any(o["kind"] == "advance" for o in outcomes.values()):
            problems.append(f"{at}: no outcome of {gate['name']} advances the item")
        for name, outcome in outcomes.items():
            the = f"{at}: the outcome {name}"
            to = outcome.get("to")
            if outcome["kind"] == "advance":
                if to is None:
                    problems.append(f"{the} advances the item and does not say where to")
                elif isinstance(to, list):
                    if len(to) < 2:
                        problems.append(f"{the} forks to one part; name it without a list")
                    problems += [f"{the} forks to {r} twice" for r in twice(to)]
                    for ref in several(to):
                        if "/" not in ref:
                            problems.append(f"{the} forks to {ref}, which is a stage; a fork names parts of its own stage")
                        elif ref.split("/")[0] != stage:
                            problems.append(f"{the} forks to {ref}, which is in another stage; a fork and its join sit in one stage")
                        else:
                            absent(ref, f"{the} goes to {ref}")
                elif to.split("/")[0] not in names:
                    problems.append(f"{the} goes to {to}, and line.yaml names no such stage")
                else:
                    absent(to, f"{the} goes to {to}")
            elif outcome["kind"] == "return":
                to_role = isinstance(to, str) and to not in here and not role_problems(to, item, policy)
                if to is None:
                    problems.append(f"{the} returns the work and does not say to whom")
                elif isinstance(to, list):
                    problems.append(f"{the} goes back to {listed(to)}; a return names one actor")
                elif to not in here and not to_role:
                    problems.append(f"{the} goes back to {to}, which is no actor of this part and no role")
                limit = outcome.get("max-rounds")
                if limit is None:
                    if not to_role:
                        problems.append(f"{the} has no round limit")
                elif not limit.startswith("policy."):
                    problems.append(f"{the} has the round limit {limit}; name a place in the policy, as policy.understand.max-rounds")
                else:
                    value = in_policy(policy, limit)
                    if value is None:
                        problems.append(f"{the} has the round limit {limit}, which policy.json does not have")
                    elif not isinstance(value, int) or isinstance(value, bool):
                        problems.append(f"{the} has the round limit {limit}, which is not a whole number in policy.json")
            if outcome["kind"] == "call":
                role, resume = outcome.get("role"), outcome.get("resume")
                if role is None:
                    problems.append(f"{the} calls a person and does not say which role")
                else:
                    problems += [f"{the} calls {reason}" for reason in role_problems(role, item, policy)]
                if resume is None:
                    problems.append(f"{the} calls a person and names no signal that resumes the item")
                else:
                    signal = resume["signal"]
                    used_signals.add(signal)
                    if signal not in item["signals"]:
                        problems.append(f"{the} is resumed by the signal {signal}, and item.yaml has no such signal")
                    elif role is not None and item["signals"][signal]["by"] != role:
                        problems.append(f"{the} calls {role}, and the signal {signal} is given by {item['signals'][signal]['by']}")
                    then, where = resume.get("then"), resume.get("at")
                    target = part_at.get(where)
                    if then is not None and where is not None:
                        problems.append(f"{the} resumes into {then} and at {where}; a call resumes one way")
                    elif then is None and where is None:
                        problems.append(f"{the} is resumed by the signal {signal} and does not say where: "
                                        "into an outcome of this gate, or at a part")
                    elif then is not None:
                        if outcomes.get(then, {}).get("kind") != "advance":
                            problems.append(f"{the} resumes into {then}, which is not an outcome of this gate that advances")
                    elif target is None:
                        if "/" in where and where.split("/")[0] in stages:
                            absent(where, f"{the} resumes at {where}")
                        else:
                            problems.append(f"{the} resumes at {where}, which is no part of a stage the model describes")
                    elif not any(a["kind"] in ("assistant", "person") and a.get("hands-over-on") == signal for a in target["actors"]):
                        problems.append(f"{the} resumes at {where}, where nobody hands over on the signal {signal}")
                    elif not any(o["kind"] == "advance" and at in ([o.get("to")] if isinstance(o.get("to"), str) else o.get("to") or [])
                                 for o in target["gate"]["outcomes"].values()):
                        problems.append(f"{the} resumes at {where}, and no outcome of {target['gate']['name']} "
                                        f"advances the item to {at}")
            for effect in outcome.get("effects", []):
                for key in ("mark", "unmark"):
                    if key in effect and effect[key] not in item["marks"]:
                        problems.append(f"{the} {key}s the item {effect[key]}, and item.yaml has no such mark")
                if "publish" in effect:
                    used_facts.add(effect["publish"])
                    if effect["publish"] not in facts:
                        problems.append(f"{the} publishes {effect['publish']}, and facts.yaml has no such fact")
                if "file-items" in effect:
                    fact = effect["file-items"].split(".")[0]
                    used_facts.add(fact)
                    if fact not in facts:
                        problems.append(f"{the} files items from {effect['file-items']}, and facts.yaml has no fact {fact}")

    # Parts side by side push to one branch, so they publish different facts
    published = {f"{n}/{p['part']}": {e["publish"] for o in p["gate"]["outcomes"].values()
                                      for e in o.get("effects", []) if "publish" in e} for n, p in parts}
    for group in groups:
        for i, first in enumerate(group):
            for second in group[i + 1:]:
                for fact in sorted(published[first] & published[second]):
                    said = f"{first} and {second} run side by side and both publish {fact}"
                    if said not in problems:
                        problems.append(said)

    # The contract of each stage: what it requires at its entry and provides at its exit
    order = [n for n in dict.fromkeys(names) if n in stages]
    left_in = {n: {a["leaves"] for p in stages[n]["parts"] for a in p["actors"] if "leaves" in a} for n in order}
    for index, n in enumerate(order):
        earlier, requires, provides = order[:index], stages[n]["requires"]["facts"], stages[n]["provides"]
        unknown = [m for m in names[:names.index(n)] if m in missing]
        read = {f for p in stages[n]["parts"] for a in p["actors"] + [p["gate"]] for f in a.get("reads", [])}
        for f in sorted(read - left_in[n] - set(requires)):
            origin = next((e for e in earlier if f in left_in[e]), None)
            if origin is not None:
                problems.append(f"{n}: reads {f} from {origin}, and does not require it")
        for f in requires:
            origin = next((e for e in earlier if f in left_in[e]), None)
            if any(f in stages[e]["provides"]["facts"] for e in earlier):
                continue
            if origin is not None:
                problems.append(f"{n}: requires {f}, which {origin} leaves and does not provide")
            elif unknown:
                gaps.append(f"{n}: requires {f}, and {listed(unknown)} is not modelled yet")
            else:
                problems.append(f"{n}: requires {f}, and no earlier stage provides it")
        for f in provides["facts"]:
            if f not in left_in[n] and n in partial:
                gaps.append(f"{n}: provides {f}, which no actor of the stage leaves yet")
            elif f not in left_in[n]:
                problems.append(f"{n}: provides {f}, and no actor of the stage leaves it")
        goes = {ref.split("/")[0] for p in stages[n]["parts"] for o in p["gate"]["outcomes"].values() if o["kind"] == "advance"
                for ref in ([o["to"]] if isinstance(o.get("to"), str) else o.get("to") or [])} - {n}
        problems += [f"{n}: an outcome advances the item to {t}, and the stage does not provide that"
                     for t in sorted(goes) if t in names and t not in provides["to"]]
        for t in provides["to"]:
            if t not in goes and n in partial:
                gaps.append(f"{n}: provides an advance to {t}, which no outcome of the stage has yet")
            elif t not in goes:
                problems.append(f"{n}: provides an advance to {t}, and no outcome of the stage goes there")
            elif t in stages:
                # Said only of a start that is sound in itself: a broken one is told where it is.
                starts = stages[t]["parts"][0]["starts-on"]
                other = starts.get("advance-from")
                if len(starts) == 1 and ("event" in starts or "signal" in starts
                                         or (isinstance(other, str) and other in names and other != n)):
                    problems.append(f"{n}: provides an advance to {t}, and {t} does not start on an advance from {n}")
        source = stages[n]["parts"][0]["starts-on"].get("advance-from")
        if isinstance(source, str) and source in stages and n not in stages[source]["provides"]["to"]:
            problems.append(f"{n}: starts on an advance from {source}, and {source} does not provide an advance to {n}")

    # What the item has when it enters a part: an owner and marks, set by an outcome before it
    assigned, marked = False, set()
    for n, part in parts:
        at = f"{n}/{part['part']}"
        if n in names and not [m for m in names[:names.index(n)] if m in missing]:
            if "owner" in part["enters-when"].get("has", []) and not assigned:
                problems.append(f"{at}: is entered by an item that has an owner, and no outcome before it assigns one")
            problems += [f"{at}: is entered by an item marked {m}, and no outcome before it marks the item so"
                         for m in part["enters-when"].get("marked", []) if m in item["marks"] and m not in marked]
        for outcome in part["gate"]["outcomes"].values():
            for effect in outcome.get("effects", []):
                assigned = assigned or bool(effect.get("assign-owner"))
                marked |= {effect["mark"]} if "mark" in effect else set()

    # Signals: who may give each, and the rule that accepts it
    for name, signal in item["signals"].items():
        problems += [f"item.yaml: the signal {name} is given by {reason}" for reason in role_problems(signal["by"], item, policy)]
        used_rules.add(signal["check"])
        if signal["check"] not in rules:
            problems.append(f"item.yaml: the signal {name} is accepted by the rule {signal['check']}, and rules.yaml has no such rule")
        elif sorted(rules[signal["check"]]["returns"]) != ["accepted", "refused"]:
            problems.append(f"item.yaml: the signal {name} is accepted by the rule {signal['check']}, which returns "
                            f"{listed(rules[signal['check']]['returns'])}; a rule that accepts a signal returns accepted and refused")
        if name not in used_signals:
            problems.append(f"item.yaml: no part uses the signal {name}")

    problems += [f"facts.yaml: no actor or gate reads or leaves the fact {f}" for f in facts if f not in used_facts and f != "item"]
    problems += [f"rules.yaml: no gate uses the rule {r}" for r in rules if r not in used_rules]
    for name, rule in rules.items():
        meant = list(rule.get("prints", {}).values())
        if twice(meant):
            problems.append(f"rules.yaml: {name} says its script prints {listed(twice(meant))} in two ways; "
                            "an outcome is printed one way")
        elif "prints" in rule and set(meant) != set(rule["returns"]):
            problems.append(f"rules.yaml: {name} says what its script prints for {listed(meant)}, "
                            f"and it returns {listed(rule['returns'])}")
    return problems, gaps


def count(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def main(argv):
    if len(argv) not in (1, 3) or (len(argv) == 3 and argv[1] != "--against"):
        print("usage: model_check.py <model dir> [--against <workflows dir>]", file=sys.stderr)
        return 2
    model, problems = model_load.load_model(argv[0])
    gaps = []
    if not problems:
        problems, gaps = consistency(model)
    if problems:
        print("\n".join(problems))
        return 1
    stages = model["stages"].values()
    actors = sum(len(p["actors"]) for s in stages for p in s["parts"])
    print(f"The model is consistent: {count(len(model['stages']), 'stage')}, {count(actors, 'actor')}, "
          f"{count(len(model['facts']['facts']), 'fact')}, {count(len(model['rules']['rules']), 'rule')}.")
    if len(argv) == 3:
        import model_conform
        if "github" not in model["bindings"]:
            problems = ["bindings/github.yaml: no such file"]
        else:
            workflows, problems = model_conform.read_workflows(argv[2])
        if not problems:
            problems, more = model_conform.conformance(model, workflows, os.path.dirname(os.path.abspath(argv[0])))
            gaps += more
        if problems:
            print("\n".join(problems))
            return 1
        bound = model["bindings"]["github"]["parts"].values()
        files = {b["workflow"] for b in bound}
        jobs = sum(len(workflows[f]["jobs"]) for f in files)
        print(f"The workflows conform: {count(len(bound), 'part')} bound to {count(len(files), 'workflow')}, {count(jobs, 'job')}.")
    never = [f"{n}/{p['part']}" for n, s in model["stages"].items() for p in s["parts"]
             if p.get("evidence", {}).get("status") == "built"]
    if never:
        print(f"Built and never run: {listed(never)}.")
    if gaps:
        print("Not modelled yet:")
        print("\n".join("  " + g for g in gaps))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
