"""Tests of the conformance checks: the line's model against the workflows that run the line.

  python3 -B -m unittest discover -s .github/line/tests -v

Each test takes this repository's model and workflows, which agree as written, changes one
thing on one side and expects the check to name it. No network, no key and no model.
"""
import copy
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

LINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(LINE, "lib"))

import model_conform  # noqa: E402
import model_load  # noqa: E402

MODEL = os.path.join(LINE, "model")
WORKFLOWS = os.path.join(os.path.dirname(LINE), "workflows")
W = "line-understand.yml"
I = "line-intake.yml"
S = "line-shape.yml"
D = "line-shape-draft.yml"
R = "line-shape-ready.yml"
GAPS = []


class Conformance(unittest.TestCase):
    def setUp(self):
        model, problems = model_load.load_model(MODEL)
        self.assertEqual(problems, [])
        workflows, problems = model_conform.read_workflows(WORKFLOWS)
        self.assertEqual(problems, [])
        self.model, self.workflows = copy.deepcopy(model), copy.deepcopy(workflows)
        self.jobs = self.workflows[W]["jobs"]
        self.binding = self.model["bindings"]["github"]
        self.bound = self.binding["parts"]["understand/main"]
        self.part = self.model["stages"]["understand"]["parts"][0]
        self.agent = self.part["actors"][0]
        self.outcomes = self.part["gate"]["outcomes"]
        self.intake = self.model["stages"]["intake"]["parts"][0]
        self.classifier = self.intake["actors"][2]
        self.intake_jobs = self.workflows[I]["jobs"]
        self.labels = self.model["policy"]["labels"]
        self.shape = self.model["stages"]["shape"]
        self.decide = self.shape["parts"][0]
        self.session = self.decide["actors"][0]
        self.rules = self.model["rules"]["rules"]

    def problems(self):
        return model_conform.conformance(self.model, self.workflows, LINE)[0]

    def agent_step(self):
        return next(s for s in self.jobs["pin-agent"]["steps"] if "agent.sh" in s.get("run", ""))

    def gate_step(self):
        return next(s for s in self.jobs["understand-gate"]["steps"] if "understand_gate.py" in s.get("run", ""))

    # As written

    def test_this_repositorys_workflows_conform_to_its_model(self):
        self.assertEqual(self.problems(), [])

    def without_part_three(self):
        del self.shape["parts"][2], self.binding["parts"]["shape/refine"]

    def test_every_workflow_of_the_line_is_bound(self):
        self.assertEqual(model_conform.conformance(self.model, self.workflows, LINE)[1], GAPS)

    def test_a_workflow_of_a_stage_modelled_in_part_is_a_gap(self):
        self.without_part_three()
        self.shape["partial"] = True
        problems, gaps = model_conform.conformance(self.model, self.workflows, LINE)
        self.assertEqual((problems, gaps), ([], [f"{R} is bound to nothing in the model yet"]))

    def test_once_every_built_stage_is_modelled_an_unbound_workflow_is_a_problem(self):
        self.without_part_three()
        problems, gaps = model_conform.conformance(self.model, self.workflows, LINE)
        self.assertEqual((problems, gaps), ([f"{R} is bound to nothing in the model"], []))

    # What is bound to what

    def test_a_modelled_part_is_bound_to_a_workflow(self):
        del self.binding["parts"]["understand/main"]
        self.assertIn("bindings/github.yaml: understand/main is bound to no workflow", self.problems())

    def test_a_part_is_bound_to_a_workflow_that_is_there(self):
        self.bound["workflow"] = "line-nope.yml"
        self.assertEqual(self.problems(), ["bindings/github.yaml: understand/main names the workflow line-nope.yml, and there is no such workflow",
                                           "line-understand.yml is bound to nothing in the model"])

    def test_the_binding_binds_a_part_the_model_has(self):
        self.binding["parts"]["understand/second"] = copy.deepcopy(self.bound)
        self.assertIn("bindings/github.yaml: binds understand/second, and the model has no such part", self.problems())

    def test_every_actor_and_gate_of_a_part_is_bound_to_a_job(self):
        del self.bound["jobs"]["mutation-sensor"]
        self.assertEqual(self.problems(), [
            "bindings/github.yaml: understand/main binds no job to mutation-sensor",
            f"{W}: the job mutation-sensor is bound to nothing in the model"])

    def test_an_actor_is_bound_to_a_job_that_is_there(self):
        self.bound["jobs"]["mutation-sensor"] = "sensor"
        self.assertIn(f"bindings/github.yaml: understand/main binds mutation-sensor to the job sensor, and {W} has no such job",
                      self.problems())

    def test_every_job_of_a_bound_workflow_is_bound(self):
        self.jobs["notify"] = {"runs-on": "ubuntu-24.04", "permissions": {}, "steps": []}
        self.assertEqual(self.problems(), [f"{W}: the job notify is bound to nothing in the model"])

    def test_the_binding_binds_an_actor_or_gate_the_part_has(self):
        self.bound["jobs"]["ghost"] = "door"
        self.assertIn("bindings/github.yaml: understand/main binds ghost, and the part has no actor or gate of that name",
                      self.problems())

    def test_the_door_is_a_job_that_is_there(self):
        self.bound["door"] = "gatekeeper"
        self.assertIn(f"bindings/github.yaml: understand/main names the door gatekeeper, and {W} has no such job", self.problems())

    # Keys and writes

    def test_an_agents_job_only_reads(self):
        self.jobs["pin-agent"]["permissions"]["issues"] = "write"
        self.assertEqual(self.problems(), [f"{W}: pin-agent runs an agent, which holds a key, and may write issues; an agent's job only reads"])

    def test_an_agents_job_holds_the_key_of_its_vendor(self):
        del self.agent_step()["env"]["ANTHROPIC_API_KEY"]
        self.assertEqual(self.problems(), [f"{W}: pin-agent runs a claude agent and holds no key; it needs ANTHROPIC_API_KEY"])

    def test_an_agents_job_holds_one_key(self):
        self.jobs["pin-agent"]["env"] = {"CODEX_API_KEY": "${{ secrets.OPENAI_API_KEY }}"}
        self.assertEqual(self.problems(), [
            f"{W}: pin-agent runs a claude agent and holds ANTHROPIC_API_KEY and OPENAI_API_KEY; "
            "an agent's job holds one key, and this one's is ANTHROPIC_API_KEY"])

    def test_only_an_agents_job_holds_a_key(self):
        for job in ("mutation-sensor", "understand-gate", "door"):
            with self.subTest(job=job):
                self.setUp()
                self.jobs[job]["env"] = {"ANTHROPIC_API_KEY": "${{ secrets.ANTHROPIC_API_KEY }}"}
                self.assertEqual(self.problems(), [f"{W}: {job} holds ANTHROPIC_API_KEY, and only an agent's job holds a key"])

    def test_the_jobs_own_token_is_not_a_key(self):
        self.jobs["door"]["env"] = {"GH_TOKEN": "${{ secrets.GITHUB_TOKEN }}"}
        self.assertEqual(self.problems(), [])

    def test_a_job_says_what_it_may_do(self):
        del self.jobs["door"]["permissions"]
        del self.workflows[W]["permissions"]
        self.assertEqual(self.problems(), [
            f"{W}: door declares no permissions and the workflow sets none, so it would get the repository's default"])

    def test_a_jobs_job_leaves_a_result_and_writes_nothing(self):
        self.jobs["mutation-sensor"]["permissions"]["issues"] = "write"
        self.assertEqual(self.problems(), [f"{W}: mutation-sensor runs a job and may write issues; a job leaves a result, and a gate's job writes"])

    def test_a_gates_job_writes_to_the_repository_only_to_publish(self):
        self.outcomes["advance"]["effects"] = [{"file-items": "pins.suspects"}]
        self.assertEqual(self.problems(), [f"{W}: understand-gate may write to the repository, and no outcome of the gate publishes a fact"])

    def test_a_gate_that_publishes_may_write_to_the_repository(self):
        self.jobs["understand-gate"]["permissions"]["contents"] = "read"
        self.assertEqual(self.problems(), [f"{W}: understand-gate may not write to the repository, and the outcome advance publishes pins"])

    # Order

    def test_a_job_waits_for_the_job_that_leaves_what_it_reads(self):
        self.jobs["mutation-sensor"]["needs"] = "door"
        self.assertEqual(self.problems(), [f"{W}: mutation-sensor reads pins and does not wait for pin-agent"])

    def test_a_gates_job_waits_for_what_the_gate_reads(self):
        self.jobs["understand-gate"]["needs"] = ["door", "pin-agent"]
        self.assertEqual(self.problems(), [f"{W}: understand-gate reads pin-report and does not wait for mutation-sensor"])

    def test_waiting_for_a_job_is_waiting_for_the_jobs_it_waits_for(self):
        self.jobs["understand-gate"]["needs"] = ["mutation-sensor"]
        self.assertEqual(self.problems(), [])

    # Agents: what is started, and with what caps

    def test_an_agents_prompt_and_result_schema_are_files_of_the_line(self):
        self.agent["prompt"] = "understand/nope.md"
        self.agent["result-schema"] = "understand/nope.schema.json"
        problems = self.problems()
        self.assertIn("understand/main: pin-agent names the prompt understand/nope.md, and the line's folder has no such file", problems)
        self.assertIn("understand/main: pin-agent names the result schema understand/nope.schema.json, and the line's folder has no such file", problems)

    def test_the_job_starts_the_prompt_the_model_names(self):
        step = self.agent_step()
        step["run"] = step["run"].replace("understand/pin-agent", "understand/other")
        self.assertEqual(self.problems(), [
            f"{W}: pin-agent starts the agent understand/other, and the model names the prompt understand/pin-agent.md "
            "and the result schema understand/pin-agent.schema.json"])

    def test_the_job_starts_the_vendor_the_model_names(self):
        step = self.agent_step()
        step["run"] = step["run"].replace("agent.sh claude", "agent.sh codex")
        self.assertIn(f"{W}: pin-agent starts a codex agent, and the model says claude", self.problems())

    def test_an_agents_job_starts_an_agent(self):
        self.agent_step()["run"] = "echo nothing to do"
        self.assertEqual(self.problems(), [f"{W}: pin-agent runs an agent and does not start one with lib/agent.sh"])

    def test_the_caps_of_the_job_are_the_caps_of_the_model(self):
        for name, word in (("AGENT_MAX_TURNS", "turns"), ("AGENT_BUDGET_USD", "usd"), ("AGENT_TIME_CAP", "seconds")):
            with self.subTest(cap=word):
                self.setUp()
                self.agent_step()["env"][name] = "7"
                self.assertEqual(self.problems(), [f"{W}: pin-agent is capped at 7 {word}, and the model says {self.agent['caps'][word]}"])

    def test_a_cap_the_job_does_not_set_is_the_default_of_the_script(self):
        del self.agent_step()["env"]["AGENT_MAX_TURNS"]
        self.assertEqual(self.problems(), [f"{W}: pin-agent is capped at 40 turns, the default of lib/agent.sh, and the model says 80"])

    def test_the_tries_of_the_job_are_the_tries_of_the_model(self):
        self.agent["tries"] = 3
        self.assertEqual(self.problems(), [f"{W}: pin-agent gets 2 tries, the default of lib/agent.sh, and the model says 3"])
        self.agent_step()["env"]["AGENT_TRIES"] = "3"
        self.assertEqual(self.problems(), [])

    # What an agent runs

    def test_an_agent_runs_as_the_script_starts_its_vendor(self):
        self.agent["runs"] = "sandbox"
        self.assertEqual(self.problems(), ["understand/main: pin-agent says it runs sandbox, and lib/agent.sh starts a claude agent with none"])

    def test_what_the_binding_says_of_a_vendor_is_shown_by_the_script(self):
        self.binding["vendors"]["claude"]["shown-by"].append("--no-such-flag")
        self.assertEqual(self.problems(), [
            "bindings/github.yaml: claude is said to run none, shown by --no-such-flag, and lib/agent.sh does not hold that text"])

    def test_the_binding_has_the_vendor_of_every_agent(self):
        del self.binding["vendors"]["claude"]
        self.assertEqual(self.problems(), ["bindings/github.yaml: no vendor claude, and intake/main has the claude agent intake-agent",
                                           "bindings/github.yaml: no vendor claude, and shape/draft has the claude agent spec-drafter",
                                           "bindings/github.yaml: no vendor claude, and understand/main has the claude agent pin-agent"])

    # What the conformance checks do not read yet

    def test_an_actor_that_runs_several_times_is_bound_and_not_yet_read(self):
        self.part["actors"].append({"name": "reviewer", "kind": "agent", "variants": ["codex", "claude"], "runs": "sandbox",
                                    "times": "policy.review.reviewers", "prompt": "understand/pin-agent.md",
                                    "result-schema": "understand/pin-agent.schema.json", "reads": ["pins"], "leaves": "reviews"})
        self.bound["jobs"]["reviewer"] = "reviewer"
        self.jobs["reviewer"] = {"runs-on": "ubuntu-24.04", "needs": "pin-agent", "permissions": {"contents": "read"}, "steps": []}
        problems, gaps = model_conform.conformance(self.model, self.workflows, LINE)
        self.assertEqual(problems, [])
        self.assertIn("understand/main: reviewer runs a number of times, and no check reads that from a workflow yet", gaps)

    def test_a_fork_is_not_yet_read_from_a_workflow(self):
        self.outcomes["advance"]["to"] = ["understand/a", "understand/b"]
        problems, gaps = model_conform.conformance(self.model, self.workflows, LINE)
        self.assertEqual(problems, [])
        self.assertIn("understand/main: forks or joins, and no check reads that from a workflow yet", gaps)

    # Caps by vendor

    def test_an_agent_names_every_cap_the_starter_puts_on_its_vendor(self):
        del self.agent["caps"]["usd"]
        self.assertEqual(self.problems(), [
            "understand/main: pin-agent names no cap on usd, and lib/agent.sh caps a claude agent on turns, usd and seconds"])

    def test_an_agent_names_no_cap_the_starter_does_not_put_on_its_vendor(self):
        self.classifier["caps"]["turns"] = 40
        self.assertEqual(self.problems(), [
            "intake/main: classifier names a cap on turns, and lib/agent.sh caps a codex agent on seconds alone"])

    # Signals and triggers

    def test_a_signal_a_part_takes_is_bound_to_a_job(self):
        del self.binding["parts"]["intake/main"]["signals"]
        self.assertEqual(self.problems(), ["bindings/github.yaml: intake/main binds no job to the signal admit",
                                           f"{I}: the job admit is bound to nothing in the model"])

    def test_a_signal_is_bound_to_a_job_that_is_there(self):
        self.binding["parts"]["intake/main"]["signals"]["admit"] = "nope"
        self.assertIn(f"bindings/github.yaml: intake/main binds the signal admit to the job nope, and {I} has no such job", self.problems())

    def test_the_job_of_a_signal_runs_the_script_of_the_rule_that_accepts_it(self):
        step = next(s for s in self.intake_jobs["admit"]["steps"] if "admit.py" in s.get("run", ""))
        step["run"] = step["run"].replace("admit.py", "other.py")
        self.assertEqual(self.problems(), [f"{I}: admit does not run lib/admit.py, the script of the rule admit-role that accepts the signal admit"])

    def test_the_job_of_a_signal_holds_no_key(self):
        self.intake_jobs["admit"]["env"] = {"ANTHROPIC_API_KEY": "${{ secrets.ANTHROPIC_API_KEY }}"}
        self.assertEqual(self.problems(), [f"{I}: admit holds ANTHROPIC_API_KEY, and only an agent's job holds a key"])

    def test_a_part_that_starts_on_an_event_has_a_workflow_that_starts_on_it(self):
        self.workflows[I][True]["issues"]["types"] = ["labeled"]
        self.assertEqual(self.problems(), [f"{I}: does not start on issues opened, and intake/main starts on the event item.filed"])

    def test_a_part_that_takes_a_signal_has_a_workflow_that_starts_on_a_label(self):
        self.workflows[I][True]["issues"]["types"] = ["opened"]
        self.assertEqual(self.problems(), [f"{I}: does not start on issues labeled, and intake/main takes the signal admit"])

    def test_a_part_that_starts_on_an_advance_has_a_workflow_another_can_start(self):
        del self.workflows[W][True]["workflow_dispatch"]
        self.assertEqual(self.problems(), [f"{W}: cannot be started by another workflow, and understand/main starts on an advance from intake"])

    def test_the_binding_says_what_each_event_is_on_github(self):
        del self.binding["triggers"]["event"]["item.filed"]
        self.assertEqual(self.problems(), ["bindings/github.yaml: no trigger for the event item.filed, and intake/main starts on it"])

    def test_a_role_that_is_called_has_a_label(self):
        del self.labels["called:tech-lead"]
        self.assertEqual(self.problems(), ["policy.json: no label called:tech-lead, and intake/main calls tech-lead"])

    def test_a_return_to_a_person_has_a_label(self):
        del self.labels["returned"]
        self.assertEqual(self.problems(), ["policy.json: no label returned, and intake/main returns the item to a person"])

    def test_a_signal_has_a_label(self):
        del self.labels["admit"]
        self.assertEqual(self.problems(), ["policy.json: no label admit, and intake/main takes the signal admit"])

    def test_a_mark_has_a_label(self):
        del self.labels["admitted"]
        self.assertEqual(self.problems(), ["policy.json: no label admitted, and intake/main marks the item admitted"])

    # States, files and rules

    def test_a_stage_the_item_enters_or_advances_to_has_a_label(self):
        del self.model["policy"]["labels"]["stage:shape"]
        self.assertEqual(self.problems(), ["policy.json: no label stage:shape, and shape/decide is entered at shape",
                                           "policy.json: no label stage:shape, and shape/draft is entered at shape",
                                           "policy.json: no label stage:shape, and shape/refine is entered at shape",
                                           "policy.json: no label stage:shape, and understand/main advances the item to shape"])
        self.setUp()
        del self.model["policy"]["labels"]["stage:understand"]
        self.assertEqual(self.problems(), ["policy.json: no label stage:understand, and intake/main advances the item to understand",
                                           "policy.json: no label stage:understand, and understand/main is entered at understand"])

    def test_a_stuck_item_has_a_label(self):
        del self.model["policy"]["labels"]["stuck"]
        self.assertEqual(self.problems(), ["policy.json: no label stuck, and intake/main has an outcome of the kind stuck",
                                           "policy.json: no label stuck, and shape/draft has an outcome of the kind stuck",
                                           "policy.json: no label stuck, and shape/refine has an outcome of the kind stuck",
                                           "policy.json: no label stuck, and understand/main has an outcome of the kind stuck"])

    def test_a_facts_schema_is_a_file_of_the_line(self):
        self.model["facts"]["facts"]["pins"]["schema"] = "understand/nope.json"
        self.assertEqual(self.problems(), ["facts.yaml: pins names the schema understand/nope.json, and the line's folder has no such file"])

    def test_a_rules_script_is_a_file_of_the_line(self):
        self.model["rules"]["rules"]["pins-hold"]["script"] = "lib/nope.py"
        self.assertIn("rules.yaml: pins-hold names the script lib/nope.py, and the line's folder has no such file", self.problems())

    def test_a_gates_job_runs_the_script_of_its_rule(self):
        step = self.gate_step()
        step["run"] = step["run"].replace("understand_gate.py", "other_gate.py")
        self.assertEqual(self.problems(), [f"{W}: understand-gate does not run lib/understand_gate.py, the script of its rule pins-hold"])


    # An attended part: the owner's session, and the signal that hands its work over

    def test_the_signal_an_assistant_hands_over_on_has_a_job(self):
        del self.binding["parts"]["shape/decide"]["signals"]
        self.assertEqual(self.problems(), ["bindings/github.yaml: shape/decide binds no job to the signal answered"])

    def test_the_workflow_of_an_attended_part_starts_on_the_signal(self):
        self.workflows[S][True] = {"workflow_dispatch": {}}
        self.assertEqual(self.problems(), [f"{S}: does not start on issues labeled, and shape/decide takes the signal answered"])

    def test_no_other_workflow_starts_an_attended_part(self):
        self.assertNotIn("workflow_dispatch", self.workflows[S][True])
        self.assertEqual(self.decide["starts-on"], {"advance-from": "understand"})
        self.assertEqual(self.problems(), [])

    def test_an_assistant_is_bound_to_no_job(self):
        self.binding["parts"]["shape/decide"]["jobs"]["owner-session"] = "commit-check"
        self.assertEqual(self.problems(), [
            "bindings/github.yaml: shape/decide binds owner-session to a job, and an assistant runs in no workflow"])

    def as_a_person(self):
        self.session["kind"] = "person"
        del self.session["skill"], self.session["may-write"]

    def test_a_person_is_bound_to_no_job_and_their_part_starts_on_their_signal(self):
        self.as_a_person()
        self.assertEqual(self.problems(), [])
        self.binding["parts"]["shape/decide"]["jobs"]["owner-session"] = "commit-check"
        self.assertEqual(self.problems(), [
            "bindings/github.yaml: shape/decide binds owner-session to a job, and a person runs in no workflow"])

    def test_a_person_needs_no_session_starter(self):
        self.as_a_person()
        del self.binding["session-starter"]
        self.assertEqual(self.problems(), [
            "bindings/github.yaml: names no session starter, and shape/refine has the assistant owner-session"])

    def test_a_return_to_a_person_who_handed_over_needs_no_label(self):
        self.as_a_person()
        self.session["for"] = "requester"
        self.model["item"]["signals"]["answered"]["by"] = "requester"
        self.decide["gate"]["outcomes"]["refused"]["to"] = "requester"
        del self.labels["returned"]
        self.assertEqual(self.problems(), ["policy.json: no label returned, and intake/main returns the item to a person"])

    def test_the_gate_of_an_attended_part_runs_the_script_of_the_rule(self):
        step = next(s for s in self.workflows[S]["jobs"]["commit-check"]["steps"] if "shape_answered.py" in s.get("run", ""))
        step["run"] = step["run"].replace("shape_answered.py", "other.py")
        self.assertEqual(self.problems(), [
            f"{S}: commit-check does not run lib/shape_answered.py, the script of its rule decisions-hold",
            f"{S}: commit-check does not run lib/shape_answered.py, the script of the rule decisions-hold that accepts the signal answered"])

    def test_an_assistants_skill_exists_and_the_session_starter_installs_it(self):
        self.session["skill"] = "shape/refine-nothing"
        self.assertEqual(self.problems(), [
            "shape/decide: owner-session names the skill shape/refine-nothing, and the line's folder has no shape/refine-nothing/SKILL.md",
            "shape/decide: owner-session names the skill shape/refine-nothing, and shape/start-session.sh does not hold refine-nothing"])

    def test_the_script_a_session_runs_exists_and_the_session_starter_installs_it(self):
        self.rules["decisions-hold"]["in-session"] = "lib/nothing.py"
        self.assertEqual(self.problems(), [
            "shape/decide: the session of owner-session runs lib/nothing.py, and shape/start-session.sh does not hold that text",
            "rules.yaml: decisions-hold names the script lib/nothing.py for the session, and the line's folder has no such file"])

    def test_a_line_with_an_assistant_names_what_starts_a_session(self):
        del self.binding["session-starter"]
        self.assertEqual(self.problems(), [
            "bindings/github.yaml: names no session starter, and shape/decide has the assistant owner-session",
            "bindings/github.yaml: names no session starter, and shape/refine has the assistant owner-session"])
        self.binding["session-starter"] = "shape/none.sh"
        self.assertEqual(self.problems(), [
            "bindings/github.yaml: names the session starter shape/none.sh, and the line's folder has no such file"])

    def test_a_mark_and_the_signal_that_sets_it_have_a_label(self):
        del self.labels["answered"]
        self.assertEqual(self.problems(), [
            "policy.json: no label answered, and shape/decide marks the item answered",
            "policy.json: no label answered, and shape/decide takes the signal answered",
            "policy.json: no label answered, and shape/draft is entered by an item marked answered"])

    # Shape's third part: an agent that reads what a session hands over

    def test_a_job_that_reads_what_a_session_hands_over_waits_for_the_job_of_the_signal(self):
        self.workflows[R]["jobs"]["reviewer"]["needs"] = []
        self.assertEqual(self.problems(), [
            f"{R}: reviewer reads spec, which is handed over on the signal ready, and does not wait for ready-check"])

    def test_a_job_that_reads_what_a_session_hands_over_runs_when_the_signal_is_accepted(self):
        del self.workflows[R]["jobs"]["reviewer"]["if"]
        self.assertEqual(self.problems(), [
            f"{R}: reviewer reads spec, which is handed over on the signal ready, and its job has no condition on "
            "needs.ready-check.outputs.passed"])

    def test_the_job_of_a_signal_may_be_another_job_than_the_gates(self):
        self.assertEqual(self.binding["parts"]["shape/refine"]["signals"], {"ready": "ready-check"})
        self.assertNotIn("ready-check", self.binding["parts"]["shape/refine"]["jobs"].values())
        self.assertEqual(self.problems(), [])

    def test_a_refused_signal_needs_no_label(self):
        """The signal's label is taken off again. Only a return to a person by a gate's own rule shows as a label."""
        del self.labels["returned"]
        self.assertEqual(self.problems(), ["policy.json: no label returned, and intake/main returns the item to a person"])


    # Shape's second part: a check an agent waits for, and a call answered in another part

    def test_an_actor_that_waits_for_a_check_waits_for_its_job(self):
        self.workflows[D]["jobs"]["reviewer"]["needs"] = "spec-drafter"
        self.assertEqual(self.problems(), [f"{D}: reviewer runs only when completeness-check passed, and does not wait for it"])

    def test_an_actor_that_waits_for_a_check_runs_on_its_result(self):
        del self.workflows[D]["jobs"]["reviewer"]["if"]
        self.assertEqual(self.problems(), [
            f"{D}: reviewer runs only when completeness-check passed, and its job has no condition on "
            "needs.completeness-check.outputs.passed"])

    def test_a_call_answered_in_another_part_needs_no_job_and_no_label_trigger_here(self):
        self.assertNotIn("issues", self.workflows[D][True])
        self.assertNotIn("signals", self.binding["parts"]["shape/draft"])
        self.assertEqual(self.problems(), [])

    def test_a_role_may_have_a_label_of_its_own_when_it_is_called(self):
        del self.labels["parked"]
        self.assertEqual(self.problems(), ["policy.json: no label parked, and shape/draft calls owner"])
        self.setUp()
        del self.binding["labels"]["call-as"]
        self.assertEqual(self.problems(), ["policy.json: no label called:owner, and shape/draft calls owner"])

    def test_a_mark_an_item_enters_with_has_a_label(self):
        self.model["stages"]["shape"]["parts"][1]["enters-when"]["marked"] = ["admitted"]
        del self.labels["admitted"]
        self.assertEqual(self.problems(), [
            "policy.json: no label admitted, and intake/main marks the item admitted",
            "policy.json: no label admitted, and shape/draft is entered by an item marked admitted"])


class ReadWorkflows(unittest.TestCase):
    def test_only_the_lines_workflows_are_read(self):
        workflows, problems = model_conform.read_workflows(WORKFLOWS)
        self.assertEqual(problems, [])
        self.assertEqual(sorted(workflows), ["line-intake.yml", "line-shape-draft.yml", "line-shape-ready.yml",
                                             "line-shape.yml", "line-understand.yml"])

    def test_a_workflow_that_is_not_yaml_is_a_problem(self):
        folder = tempfile.mkdtemp()
        with open(os.path.join(folder, "line-x.yml"), "w", encoding="utf-8") as f:
            f.write("jobs: [unclosed\n")
        workflows, problems = model_conform.read_workflows(folder)
        self.assertEqual(workflows, {})
        self.assertEqual(len(problems), 1)
        self.assertRegex(problems[0], r"^line-x.yml: not YAML: ")

    def test_a_workflow_with_no_jobs_is_a_problem(self):
        folder = tempfile.mkdtemp()
        with open(os.path.join(folder, "line-x.yml"), "w", encoding="utf-8") as f:
            f.write("name: nothing\n")
        self.assertEqual(model_conform.read_workflows(folder), ({}, ["line-x.yml: has no jobs"]))

    def test_a_folder_that_is_not_there_is_a_problem(self):
        folder = os.path.join(tempfile.mkdtemp(), "workflows")
        self.assertEqual(model_conform.read_workflows(folder), ({}, [f"{folder}: no such folder"]))


class CommandLine(unittest.TestCase):
    def run_check(self, *args):
        return subprocess.run([sys.executable, "-B", os.path.join(LINE, "lib", "model_check.py"), *args],
                              capture_output=True, text=True)

    def test_the_model_and_the_workflows_of_this_repository_agree(self):
        p = self.run_check(MODEL, "--against", WORKFLOWS)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        lines = p.stdout.splitlines()
        self.assertEqual(lines[:2], ["The model is consistent: 3 stages, 11 actors, 12 facts, 7 rules.",
                                     "The workflows conform: 5 parts bound to 5 workflows, 19 jobs."])
        self.assertEqual(lines[2:], ["Built and never run: shape/refine."])

    def test_a_workflow_that_departs_from_the_model_exits_1_and_names_it(self):
        folder = tempfile.mkdtemp()
        for name in os.listdir(WORKFLOWS):
            shutil.copy(os.path.join(WORKFLOWS, name), folder)
        path = os.path.join(folder, W)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertIn('AGENT_MAX_TURNS: "80"', text)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text.replace('AGENT_MAX_TURNS: "80"', 'AGENT_MAX_TURNS: "200"'))
        p = self.run_check(MODEL, "--against", folder)
        self.assertEqual((p.returncode, p.stdout.splitlines()),
                         (1, ["The model is consistent: 3 stages, 11 actors, 12 facts, 7 rules.",
                              f"{W}: pin-agent is capped at 200 turns, and the model says 80"]))

    def test_against_needs_a_folder(self):
        p = self.run_check(MODEL, "--against")
        self.assertEqual(p.returncode, 2)
        self.assertIn("model_check.py <model dir> [--against <workflows dir>]", p.stderr)


if __name__ == "__main__":
    unittest.main()
