"""Tests of the checks on the line's model. Run from the repository's root:

  python3 -B -m unittest discover -s .github/line/tests -v

Each test takes this repository's model, which is right as written, breaks one thing in it
and expects the check to name that thing. They need no network, no key and no model.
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

import model_check  # noqa: E402
import model_load  # noqa: E402

MODEL = os.path.join(LINE, "model")
GAPS = []


class Consistency(unittest.TestCase):
    def setUp(self):
        model, problems = model_load.load_model(MODEL)
        self.assertEqual(problems, [])
        self.model = copy.deepcopy(model)
        self.part = self.model["stages"]["understand"]["parts"][0]
        self.agent, self.sensor = self.part["actors"]
        self.gate = self.part["gate"]
        self.outcomes = self.gate["outcomes"]
        self.intake = self.model["stages"]["intake"]["parts"][0]
        self.admission = self.intake["gate"]["outcomes"]
        self.item = self.model["item"]

    def problems(self):
        return model_check.consistency(self.model)[0]

    def gaps(self):
        return model_check.consistency(self.model)[1]

    # The model as written

    def test_this_repositorys_model_is_consistent(self):
        self.assertEqual(self.problems(), [])

    def test_what_is_not_modelled_yet_is_a_gap_and_not_a_problem(self):
        self.assertEqual(self.gaps(), GAPS)

    # The line and its stage files

    def test_a_stage_file_for_a_stage_the_line_does_not_name(self):
        self.model["line"]["stages"] = [s for s in self.model["line"]["stages"] if s["name"] != "understand"]
        self.assertIn("stages/understand.yaml: line.yaml names no stage understand", self.problems())

    def test_a_proposed_stage_has_no_stage_file(self):
        self.model["line"]["stages"][1]["proposed"] = True
        self.assertEqual(self.problems(), ["line.yaml: understand is marked proposed and has a stage file"])

    def test_the_line_names_a_stage_once(self):
        self.model["line"]["stages"].append({"name": "design", "proposed": True})
        self.assertEqual(self.problems(), ["line.yaml: the stage design is named twice"])

    def test_a_stage_names_a_part_once(self):
        self.model["stages"]["understand"]["parts"].append(copy.deepcopy(self.part))
        self.assertIn("understand: two parts are named main", self.problems())

    # How a part starts

    def test_a_part_starts_on_one_thing(self):
        self.part["starts-on"]["event"] = "item.filed"
        self.assertEqual(self.problems(), ["understand/main: starts on advance-from and event; a part starts on one thing"])

    def test_a_part_starts_on_something(self):
        self.part["starts-on"] = {}
        self.assertEqual(self.problems(), ["understand/main: starts on nothing"])

    def test_a_part_that_starts_on_an_advance_names_a_stage_of_the_line(self):
        self.part["starts-on"] = {"advance-from": "triage"}
        self.assertEqual(self.problems(), ["understand/main: starts on an advance from triage, and line.yaml names no such stage"])

    def test_a_part_is_entered_at_a_stage_of_the_line(self):
        self.part["enters-when"]["stage"] = "triage"
        self.assertEqual(self.problems(), ["understand/main: is entered at the stage triage, and line.yaml names no such stage"])

    # Facts

    def test_an_actor_reads_a_fact_the_model_has(self):
        self.agent["reads"].append("weather")
        self.assertEqual(self.problems(), ["understand/main: pin-agent reads weather, and facts.yaml has no such fact"])

    def test_an_actor_leaves_a_fact_the_model_has(self):
        self.sensor["leaves"] = "report"
        self.assertIn("understand/main: mutation-sensor leaves report, and facts.yaml has no such fact", self.problems())

    def test_a_gate_reads_a_fact_the_model_has(self):
        self.gate["reads"] = ["pins", "weather"]
        self.assertIn("understand/main: understand-gate reads weather, and facts.yaml has no such fact", self.problems())

    def test_a_fact_is_left_by_one_actor(self):
        self.sensor["leaves"] = "pins"
        self.assertIn("the fact pins is left twice: by pin-agent (understand/main) and by mutation-sensor (understand/main)",
                      self.problems())

    def test_an_actor_does_not_read_what_it_leaves(self):
        self.agent["reads"].append("pins")
        self.assertEqual(self.problems(), ["understand/main: pin-agent reads pins, which it leaves itself"])

    def test_two_actors_do_not_wait_for_each_other(self):
        self.agent["reads"].append("pin-report")
        self.assertEqual(self.problems(), [
            "understand/main: mutation-sensor and pin-agent each wait for what the other leaves"])

    def test_three_actors_do_not_wait_in_a_circle(self):
        self.model["facts"]["facts"]["extra"] = {"about": "Something more."}
        self.agent["reads"].append("extra")
        self.part["actors"].append({"name": "third", "kind": "job", "runs": "host", "reads": ["pin-report"], "leaves": "extra"})
        self.assertEqual(self.problems(), ["understand/main: mutation-sensor, pin-agent and third wait for each other in a circle"])

    def test_a_gap_names_every_earlier_stage_that_is_not_modelled(self):
        self.model["facts"]["facts"]["weather"] = {"about": "Rain or shine."}
        self.agent["reads"].append("weather")
        self.model["line"]["stages"][1:1] = [{"name": "triage"}, {"name": "sorting"}]
        self.assertEqual(self.problems(), [])
        self.assertIn("understand/main: pin-agent reads weather, which no actor leaves yet; triage and sorting are not modelled",
                      self.gaps())

    def test_a_fact_is_left_before_it_is_read(self):
        later = copy.deepcopy(self.part)
        later["part"] = "second"
        later["actors"] = [{"name": "forecaster", "kind": "job", "runs": "host", "leaves": "forecast"}]
        self.model["stages"]["understand"]["parts"].append(later)
        self.model["facts"]["facts"]["forecast"] = {"about": "What comes."}
        self.agent["reads"].append("forecast")
        self.assertIn("understand/main: pin-agent reads forecast, which is left later, by forecaster (understand/second)",
                      self.problems())

    def test_a_fact_nobody_leaves_is_a_problem_once_every_earlier_stage_is_modelled(self):
        self.model["facts"]["facts"]["weather"] = {"about": "Rain or shine."}
        self.agent["reads"].append("weather")
        self.assertEqual(self.problems(), ["understand/main: pin-agent reads weather, which no actor leaves"])

    def test_the_item_is_read_and_never_left(self):
        self.sensor["leaves"] = "item"
        self.assertIn("understand/main: mutation-sensor leaves item, and no actor leaves the item", self.problems())

    def test_a_fact_the_model_has_is_read_or_left_by_someone(self):
        self.model["facts"]["facts"]["weather"] = {"about": "Rain or shine."}
        self.assertEqual(self.problems(), ["facts.yaml: no actor or gate reads or leaves the fact weather"])

    # Gates and rules

    def test_a_gate_uses_a_rule_the_model_has(self):
        self.gate["rule"] = "coin-toss"
        self.assertIn("understand/main: understand-gate uses the rule coin-toss, and rules.yaml has no such rule", self.problems())

    def test_a_gate_reads_what_its_rule_reads(self):
        self.gate["reads"] = ["pins"]
        self.assertEqual(self.problems(), [
            "understand/main: understand-gate reads pins, and its rule pins-hold reads pins and pin-report"])

    def test_a_gates_outcomes_are_the_ones_its_rule_returns(self):
        del self.outcomes["stuck"]
        self.assertEqual(self.problems(), [
            "understand/main: understand-gate has the outcomes advance and return, "
            "and its rule pins-hold returns advance, return and stuck"])

    def test_an_outcome_a_call_resumes_into_is_not_one_the_rule_returns(self):
        self.assertNotIn("admitted", self.model["rules"]["rules"]["admission"]["returns"])
        self.assertIn("admitted", self.admission)
        self.assertEqual(self.problems(), [])

    def test_an_outcome_is_returned_by_the_rule_or_resumed_into(self):
        self.admission["waved-through"] = {"kind": "advance", "to": "understand"}
        self.assertEqual(self.problems(), [
            "intake/main: admission-gate has the outcome waved-through, which its rule admission does not return "
            "and no call resumes into"])

    def test_an_owner_is_assigned_only_when_a_person_gave_a_signal(self):
        self.model["rules"]["rules"]["admission"]["returns"].append("admitted")
        self.assertEqual(self.problems(), [
            "intake/main: the outcome admitted assigns an owner, and the rule admission can return it with no person; "
            "the owner is the person who gave the signal"])

    def test_an_outcome_that_assigns_an_owner_is_one_a_call_resumes_into(self):
        self.outcomes["advance"]["effects"].append({"assign-owner": True})
        self.assertIn("understand/main: the outcome advance assigns an owner, and the rule pins-hold can return it with no person; "
                      "the owner is the person who gave the signal", self.problems())

    def test_a_rule_the_model_has_is_used_by_a_gate(self):
        self.model["rules"]["rules"]["coin-toss"] = {"about": "Heads.", "reads": ["pins"], "returns": ["advance"], "script": "lib/x.py"}
        self.assertEqual(self.problems(), ["rules.yaml: no gate uses the rule coin-toss"])

    # Outcomes

    def test_a_part_can_advance(self):
        self.outcomes["advance"]["kind"] = "stuck"
        self.assertIn("understand/main: no outcome of understand-gate advances the item", self.problems())

    def test_an_advance_names_where_the_item_goes(self):
        del self.outcomes["advance"]["to"]
        self.assertEqual(self.problems(), ["understand/main: the outcome advance advances the item and does not say where to",
                                           "understand: provides an advance to shape, and no outcome of the stage goes there"])

    def test_an_advance_goes_to_a_stage_of_the_line(self):
        self.outcomes["advance"]["to"] = "production"
        self.assertEqual(self.problems(), ["understand/main: the outcome advance goes to production, and line.yaml names no such stage",
                                           "understand: provides an advance to shape, and no outcome of the stage goes there"])

    def test_an_advance_may_go_to_a_proposed_stage(self):
        passed = self.model["stages"]["shape"]["parts"][2]["gate"]["outcomes"]["passed"]
        design = next(s for s in self.model["line"]["stages"] if s["name"] == "design")
        self.assertEqual((passed["to"], design.get("proposed")), ("design", True))
        self.assertEqual(self.problems(), [])

    def test_a_return_goes_to_an_actor_of_its_part(self):
        self.outcomes["return"]["to"] = "spec-drafter"
        self.assertEqual(self.problems(), ["understand/main: the outcome return goes back to spec-drafter, which is no actor of this part and no role"])

    def test_a_return_says_who_gets_the_work_back(self):
        del self.outcomes["return"]["to"]
        self.assertEqual(self.problems(), ["understand/main: the outcome return returns the work and does not say to whom"])

    def test_a_return_has_a_round_limit(self):
        del self.outcomes["return"]["max-rounds"]
        self.assertEqual(self.problems(), ["understand/main: the outcome return has no round limit"])

    def test_a_round_limit_is_a_place_in_the_policy(self):
        self.outcomes["return"]["max-rounds"] = "policy.understand.rounds"
        self.assertEqual(self.problems(), ["understand/main: the outcome return has the round limit policy.understand.rounds, which policy.json does not have"])

    def test_a_round_limit_is_named_and_not_written_out(self):
        self.outcomes["return"]["max-rounds"] = "3"
        self.assertEqual(self.problems(), ["understand/main: the outcome return has the round limit 3; name a place in the policy, as policy.understand.max-rounds"])

    def test_a_round_limit_is_a_whole_number_in_the_policy(self):
        self.model["policy"]["understand"]["max-rounds"] = "three"
        self.assertEqual(self.problems(), ["understand/main: the outcome return has the round limit policy.understand.max-rounds, which is not a whole number in policy.json"])

    def test_an_effect_names_a_fact_the_model_has(self):
        self.outcomes["advance"]["effects"] = [{"publish": "weather"}, {"file-items": "forecast.days"}]
        self.assertEqual(self.problems(), [
            "understand/main: the outcome advance publishes weather, and facts.yaml has no such fact",
            "understand/main: the outcome advance files items from forecast.days, and facts.yaml has no fact forecast"])

    # What an actor holds, runs and writes

    def test_an_actor_is_named_once_in_its_part(self):
        self.sensor["name"] = "pin-agent"
        self.assertIn("understand/main: two actors are named pin-agent", self.problems())

    def test_an_agent_holds_a_key_so_it_does_not_run_on_the_host(self):
        self.agent["runs"] = "host"
        self.assertEqual(self.problems(), ["understand/main: pin-agent is an agent and holds a key, so it runs none or sandbox; it says host"])

    def test_an_agent_says_what_a_run_of_it_needs(self):
        for key in ("vendor", "runs", "caps", "tries", "prompt", "result-schema", "leaves"):
            with self.subTest(key=key):
                self.setUp()
                del self.agent[key]
                self.assertIn(f"understand/main: pin-agent is an agent and has no {key}", self.problems())

    def test_an_agent_has_at_least_one_cap(self):
        self.agent["caps"] = {}
        self.assertEqual(self.problems(), ["understand/main: pin-agent is an agent and has no cap"])

    # People: who may enter, who is called, and the signal that resumes

    def test_an_item_enters_when_a_group_of_people_filed_it(self):
        self.intake["enters-when"]["filed-by"] = "customers"
        self.assertEqual(self.problems(), ["intake/main: is entered by an item that customers filed, and people.json has no such group"])

    def test_an_item_enters_with_fields_the_item_has(self):
        self.part["enters-when"]["has"] = ["owner", "budget"]
        self.assertEqual(self.problems(), ["understand/main: is entered by an item that has budget, and item.yaml has no such field"])

    def test_a_part_starts_on_an_event_the_item_has(self):
        self.intake["starts-on"] = {"event": "item.closed"}
        self.assertEqual(self.problems(), ["intake/main: starts on the event item.closed, and item.yaml has no such event"])

    def test_a_part_starts_on_a_signal_the_item_has(self):
        self.intake["starts-on"] = {"signal": "go"}
        self.assertEqual(self.problems(), ["intake/main: starts on the signal go, and item.yaml has no such signal"])

    def test_a_return_may_go_to_a_role_and_then_needs_no_round_limit(self):
        self.assertEqual(self.admission["returned"], {"kind": "return", "to": "requester"})
        self.admission["returned"]["to"] = "tech-lead"
        self.assertEqual(self.problems(), [])

    def test_a_call_names_a_role(self):
        del self.admission["called"]["role"]
        self.assertEqual(self.problems(), ["intake/main: the outcome called calls a person and does not say which role"])

    def test_a_call_names_a_role_of_the_item_or_the_policy(self):
        self.admission["called"]["role"] = "manager"
        self.assertIn("intake/main: the outcome called calls manager, which is no role of the item or the policy", self.problems())

    def test_a_role_picked_by_the_items_type_is_a_role_for_every_type(self):
        self.model["policy"]["types"]["defect"]["admitted-by"] = "nobody"
        self.assertIn("intake/main: the outcome called calls policy.types.{type}.admitted-by, "
                      "which is nobody for the type defect, and that is no role", self.problems())

    def test_a_role_picked_from_the_policy_is_in_the_policy_for_every_type(self):
        del self.model["policy"]["types"]["technical"]["admitted-by"]
        self.assertIn("intake/main: the outcome called calls policy.types.{type}.admitted-by, "
                      "which policy.json does not have for the type technical", self.problems())

    def test_a_role_is_picked_by_a_field_the_item_has(self):
        self.admission["called"]["role"] = "policy.types.{colour}.admitted-by"
        self.assertIn("intake/main: the outcome called calls policy.types.{colour}.admitted-by, and item.yaml has no field colour",
                      self.problems())

    def test_a_call_names_the_signal_that_resumes_the_item(self):
        del self.admission["called"]["resume"]
        self.assertIn("intake/main: the outcome called calls a person and names no signal that resumes the item", self.problems())

    def test_a_call_is_resumed_by_a_signal_the_item_has(self):
        self.admission["called"]["resume"]["signal"] = "go"
        self.assertIn("intake/main: the outcome called is resumed by the signal go, and item.yaml has no such signal", self.problems())

    def test_a_call_resumes_into_an_outcome_that_advances(self):
        self.admission["called"]["resume"]["then"] = "returned"
        self.assertEqual(self.problems(), [
            "intake/main: admission-gate has the outcome admitted, which its rule admission does not return and no call resumes into",
            "intake/main: the outcome called resumes into returned, which is not an outcome of this gate that advances"])

    def test_the_role_called_is_the_role_that_may_give_the_signal(self):
        self.item["signals"]["admit"]["by"] = "owner"
        self.assertEqual(self.problems(), [
            "intake/main: the outcome called calls policy.types.{type}.admitted-by, and the signal admit is given by owner"])

    def test_a_signal_is_given_by_a_role(self):
        self.item["signals"]["admit"]["by"] = "manager"
        self.assertIn("item.yaml: the signal admit is given by manager, which is no role of the item or the policy", self.problems())

    def test_a_signal_is_accepted_by_a_rule_the_model_has(self):
        self.item["signals"]["admit"]["check"] = "nope"
        self.assertIn("item.yaml: the signal admit is accepted by the rule nope, and rules.yaml has no such rule", self.problems())

    def test_a_signal_the_item_has_is_used_by_a_part(self):
        self.item["signals"]["nudge"] = {"about": "A poke.", "by": "owner", "check": "admit-role"}
        self.assertEqual(self.problems(), ["item.yaml: no part uses the signal nudge"])

    def test_a_mark_is_one_the_item_has(self):
        self.admission["admitted"]["effects"] = [{"assign-owner": True}, {"mark": "blessed"}]
        self.assertEqual(self.problems(), ["intake/main: the outcome admitted marks the item blessed, and item.yaml has no such mark"])

    def test_an_agent_writes_nothing(self):
        self.agent["may-write"] = ["src/"]
        self.assertEqual(self.problems(), ["understand/main: pin-agent is an agent and writes nothing; it has may-write"])

    def test_a_job_holds_no_key(self):
        self.sensor["vendor"] = "claude"
        self.assertEqual(self.problems(), ["understand/main: mutation-sensor is a job and calls no model; it has vendor"])

    def test_a_job_has_nothing_of_an_agents(self):
        for key, value in (("caps", {"turns": 1}), ("tries", 2), ("prompt", "x.md"), ("result-schema", "x.json"), ("may-write", ["x"])):
            with self.subTest(key=key):
                self.setUp()
                self.sensor[key] = value
                self.assertIn(f"understand/main: mutation-sensor is a job and calls no model; it has {key}", self.problems())

    def test_a_job_runs_on_the_host(self):
        self.sensor["runs"] = "sandbox"
        self.assertEqual(self.problems(), ["understand/main: mutation-sensor is a job, and a job runs on the host; it says sandbox"])

    def test_a_job_says_that_it_runs_and_what_it_leaves(self):
        for key in ("runs", "leaves"):
            with self.subTest(key=key):
                self.setUp()
                del self.sensor[key]
                self.assertIn(f"understand/main: mutation-sensor is a job and has no {key}", self.problems())


class Attended(unittest.TestCase):
    """A part where a person works with an assistant, on their own computer. Shape's first
    part is one: the owner decides in a session, and hands the decisions over on a signal."""

    def setUp(self):
        model, problems = model_load.load_model(MODEL)
        self.assertEqual(problems, [])
        self.model = copy.deepcopy(model)
        self.shape = self.model["stages"]["shape"]
        self.part = self.shape["parts"][0]
        self.session = self.part["actors"][0]
        self.answered = self.model["item"]["signals"]["answered"]
        self.rule = self.model["rules"]["rules"]["decisions-hold"]
        self.understand = self.model["stages"]["understand"]["parts"][0]

    def problems(self):
        return model_check.consistency(self.model)[0]

    def test_an_assistant_says_whom_it_acts_for_its_skill_its_paths_what_it_leaves_and_its_signal(self):
        for key in ("for", "skill", "may-write", "leaves", "hands-over-on"):
            session = copy.deepcopy(self.session)
            del self.session[key]
            self.assertIn(f"shape/decide: owner-session is an assistant and has no {key}", self.problems())
            self.session.update(session)

    def test_an_assistant_names_at_least_one_path_it_may_write(self):
        self.session["may-write"] = []
        self.assertEqual(self.problems(), ["shape/decide: owner-session is an assistant and names no path it may write"])

    def test_an_assistant_works_with_its_persons_own_key_on_their_computer(self):
        for key, value in (("vendor", "claude"), ("caps", {"turns": 1}), ("tries", 2), ("prompt", "x.md"),
                           ("result-schema", "x.json"), ("runs", "host"), ("times", "policy.shape.max-rounds")):
            self.session[key] = value
            self.assertIn(f"shape/decide: owner-session is an assistant, on its person's computer with their own key; it has {key}",
                          self.problems())
            del self.session[key]

    def test_an_assistant_acts_for_a_role(self):
        self.session["for"] = "manager"
        self.assertIn("shape/decide: owner-session acts for manager, which is no role of the item or the policy", self.problems())

    def test_an_assistant_hands_over_on_a_signal_of_the_item(self):
        self.session["hands-over-on"] = "done"
        self.assertEqual(self.problems(), [
            "shape/decide: owner-session hands over on the signal done, and item.yaml has no such signal",
            "shape/draft: the outcome parked resumes at shape/decide, where nobody hands over on the signal answered"])

    def test_the_person_an_assistant_acts_for_gives_its_signal(self):
        self.answered["by"] = "requester"
        self.assertEqual(self.problems(), [
            "shape/decide: owner-session acts for owner, and the signal answered is given by requester",
            "shape/draft: the outcome parked calls owner, and the signal answered is given by requester"])

    def test_the_session_runs_the_rule_that_accepts_its_signal(self):
        del self.rule["in-session"]
        self.assertEqual(self.problems(), [
            "shape/decide: owner-session hands over on the signal answered, and the rule decisions-hold that accepts it "
            "names no script for the session"])

    def test_only_an_assistant_acts_for_a_person(self):
        agent, sensor = self.understand["actors"]
        for key, value in (("for", "owner"), ("skill", "shape/refine-item"), ("hands-over-on", "answered")):
            agent[key] = sensor[key] = value
            problems = self.problems()
            only = "only an assistant has skill" if key == "skill" else f"only a person or an assistant has {key}"
            self.assertIn(f"understand/main: pin-agent is an agent; {only}", problems)
            self.assertIn(f"understand/main: mutation-sensor is a job; {only}", problems)
            del agent[key], sensor[key]

    def test_a_refused_signal_goes_back_to_the_person_with_no_round_limit(self):
        self.assertEqual(self.part["gate"]["outcomes"]["refused"], {"kind": "return", "to": "owner"})
        self.assertEqual(self.problems(), [])

    def test_a_part_that_is_missing_from_a_whole_stage_is_a_problem(self):
        self.part["gate"]["outcomes"]["accepted"]["to"] = "shape/later"
        problems, gaps = model_check.consistency(self.model)
        self.assertIn("shape/decide: the outcome accepted goes to shape/later, and shape has no such part", problems)
        self.assertEqual(gaps, [])

    def test_a_part_still_to_come_is_a_gap_while_the_stage_file_says_partial(self):
        self.shape["partial"] = True
        self.part["starts-on"]["advance-from"] = "shape/before"
        problems, gaps = model_check.consistency(self.model)
        self.assertEqual(problems, [])
        self.assertEqual(gaps, ["shape is modelled in part: its stage file says partial",
                                "shape/decide: starts on an advance from shape/before, a part that is not modelled yet"])


class Contract(unittest.TestCase):
    """What a stage requires at its entry and provides at its exit. Its parts may read from
    earlier stages no more than it requires, and must leave at least what it provides."""

    def setUp(self):
        model, problems = model_load.load_model(MODEL)
        self.assertEqual(problems, [])
        self.model = copy.deepcopy(model)
        self.intake, self.understand, self.shape = (self.model["stages"][n] for n in ("intake", "understand", "shape"))

    def problems(self):
        return model_check.consistency(self.model)[0]

    def test_each_stage_says_what_it_requires_and_provides(self):
        self.assertEqual((self.intake["requires"], self.intake["provides"]),
                         ({"facts": []}, {"facts": ["intake-notes", "proof", "classification"], "to": ["understand"]}))
        self.assertEqual((self.understand["requires"], self.understand["provides"]),
                         ({"facts": ["intake-notes", "proof", "classification"]}, {"facts": ["pins", "pin-report"], "to": ["shape"]}))
        self.assertEqual((self.shape["requires"], self.shape["provides"]),
                         ({"facts": ["intake-notes", "pins", "pin-report"]}, {"facts": ["decisions", "spec"], "to": ["design"]}))
        self.assertEqual(self.problems(), [])

    # Entry: facts from earlier stages

    def test_a_stage_reads_from_an_earlier_stage_only_what_it_requires(self):
        self.shape["requires"]["facts"].remove("pins")
        self.assertEqual(self.problems(), ["shape: reads pins from understand, and does not require it"])

    def test_a_stage_may_require_more_than_its_parts_read(self):
        self.shape["requires"]["facts"].append("proof")
        self.assertEqual(self.problems(), [])

    def test_what_a_stage_requires_is_provided_by_an_earlier_stage(self):
        self.understand["provides"]["facts"].remove("pins")
        self.assertEqual(self.problems(), ["shape: requires pins, which understand leaves and does not provide"])

    def test_a_stage_requires_nothing_of_itself_or_of_a_later_stage(self):
        self.understand["requires"]["facts"].append("spec")
        self.assertEqual(self.problems(), ["understand: requires spec, and no earlier stage provides it"])

    # Exit: facts for later stages

    def test_a_stage_leaves_what_it_provides(self):
        self.shape["provides"]["facts"].append("pins")
        self.assertEqual(self.problems(), ["shape: provides pins, and no actor of the stage leaves it"])

    def test_a_stage_may_leave_more_than_it_provides(self):
        left = {a["leaves"] for p in self.shape["parts"] for a in p["actors"]}
        self.assertEqual(sorted(left - set(self.shape["provides"]["facts"])), ["completeness", "draft", "draft-review", "spec-review"])
        self.assertEqual(self.problems(), [])

    def test_what_a_stage_modelled_in_part_does_not_leave_yet_is_a_gap(self):
        self.shape["partial"] = True
        self.shape["provides"]["facts"].append("pins")
        problems, gaps = model_check.consistency(self.model)
        self.assertEqual(problems, [])
        self.assertIn("shape: provides pins, which no actor of the stage leaves yet", gaps)

    # Exit: where an item goes

    def test_a_stage_provides_every_advance_out_of_it(self):
        self.shape["provides"]["to"] = []
        self.assertEqual(self.problems(), ["shape: an outcome advances the item to design, and the stage does not provide that"])

    def test_a_stage_has_every_advance_it_provides(self):
        self.shape["provides"]["to"].append("review")
        self.assertEqual(self.problems(), ["shape: provides an advance to review, and no outcome of the stage goes there"])

    def test_two_stages_agree_on_the_advance_between_them(self):
        self.shape["parts"][0]["starts-on"]["advance-from"] = "intake"
        self.assertEqual(self.problems(), [
            "understand: provides an advance to shape, and shape does not start on an advance from understand",
            "shape: starts on an advance from intake, and intake does not provide an advance to shape"])

    # Entry: what the item has

    def test_an_item_has_an_owner_only_after_an_outcome_assigned_one(self):
        admitted = self.intake["parts"][0]["gate"]["outcomes"]["admitted"]
        admitted["effects"] = [e for e in admitted["effects"] if "assign-owner" not in e]
        self.assertEqual(self.problems(), [f"{at}: is entered by an item that has an owner, and no outcome before it assigns one"
                                           for at in ("understand/main", "shape/decide", "shape/draft", "shape/refine")])

    def test_an_item_has_a_mark_only_after_an_outcome_set_it(self):
        accepted = self.shape["parts"][0]["gate"]["outcomes"]["accepted"]
        del accepted["effects"]
        self.assertEqual(self.problems(), ["shape/draft: is entered by an item marked answered, and no outcome before it marks the item so"])


class Person(unittest.TestCase):
    """A person who leaves a fact with no assistant: a reviewer or an approver, say. No stage of
    this repository has one yet, so the tests turn the owner's session of Shape's first part into
    a person acting by hand."""

    def setUp(self):
        model, problems = model_load.load_model(MODEL)
        self.assertEqual(problems, [])
        self.model = copy.deepcopy(model)
        self.person = self.model["stages"]["shape"]["parts"][0]["actors"][0]
        self.person["kind"] = "person"
        del self.person["skill"], self.person["may-write"]
        self.rules = self.model["rules"]["rules"]

    def problems(self):
        return model_check.consistency(self.model)[0]

    def test_a_person_may_leave_a_fact_and_hand_it_over_on_a_signal(self):
        self.assertEqual({k: self.person[k] for k in ("kind", "for", "leaves", "hands-over-on")},
                         {"kind": "person", "for": "owner", "leaves": "decisions", "hands-over-on": "answered"})
        self.assertEqual(self.problems(), [])

    def test_a_person_says_the_role_what_they_leave_and_their_signal(self):
        for key in ("for", "leaves", "hands-over-on"):
            kept = self.person.pop(key)
            self.assertIn(f"shape/decide: owner-session is a person and has no {key}", self.problems())
            self.person[key] = kept

    def test_a_person_acts_by_hand(self):
        for key, value in (("vendor", "claude"), ("caps", {"turns": 1}), ("tries", 2), ("prompt", "x.md"), ("result-schema", "x.json"),
                           ("runs", "host"), ("times", "policy.shape.max-rounds"), ("skill", "shape/refine-item"), ("may-write", ["x"])):
            self.person[key] = value
            self.assertIn(f"shape/decide: owner-session is a person and acts by hand; it has {key}", self.problems())
            del self.person[key]

    def test_a_person_acts_in_a_role_and_gives_the_signal_themselves(self):
        self.person["for"] = "manager"
        self.assertIn("shape/decide: owner-session acts for manager, which is no role of the item or the policy", self.problems())
        self.person["for"] = "requester"
        self.assertEqual(self.problems(), ["shape/decide: owner-session acts for requester, and the signal answered is given by owner"])

    def test_a_person_runs_no_session_so_the_rule_needs_no_script_for_one(self):
        del self.rules["decisions-hold"]["in-session"]
        self.assertEqual(self.problems(), [])

    def test_a_call_may_resume_where_a_person_hands_over(self):
        parked = self.model["stages"]["shape"]["parts"][1]["gate"]["outcomes"]["parked"]
        self.assertEqual(parked["resume"], {"signal": "answered", "at": "shape/decide"})
        self.assertEqual(self.problems(), [])


class Drafted(unittest.TestCase):
    """Shape's second part: an agent drafts, a check and a second agent judge the draft, and
    the gate may call the owner, who answers in the session of the part before."""

    def setUp(self):
        model, problems = model_load.load_model(MODEL)
        self.assertEqual(problems, [])
        self.model = copy.deepcopy(model)
        self.shape = self.model["stages"]["shape"]
        self.decide, self.part = self.shape["parts"][:2]
        self.drafter, self.check, self.reviewer = self.part["actors"]
        self.parked = self.part["gate"]["outcomes"]["parked"]

    def problems(self):
        return model_check.consistency(self.model)[0]

    # An actor that runs only when a check passed

    def test_the_check_an_actor_waits_for_is_an_actor_of_its_part(self):
        self.reviewer["requires-passed"] = ["spell-check"]
        self.assertEqual(self.problems(), ["shape/draft: reviewer runs only when spell-check passed, and the part has no such actor"])

    def test_the_check_an_actor_waits_for_is_a_job(self):
        self.reviewer["requires-passed"] = ["spec-drafter"]
        self.assertEqual(self.problems(), [
            "shape/draft: reviewer runs only when spec-drafter passed, and spec-drafter is an agent; a check is a job"])

    def test_an_actor_does_not_wait_for_its_own_check(self):
        self.check["requires-passed"] = ["completeness-check"]
        self.assertEqual(self.problems(), ["shape/draft: completeness-check runs only when it passed itself"])

    def test_waiting_for_a_check_counts_as_waiting(self):
        self.drafter["requires-passed"] = ["completeness-check"]
        self.assertEqual(self.problems(), ["shape/draft: completeness-check and spec-drafter each wait for what the other leaves"])

    # Who may enter

    def test_an_item_enters_with_marks_the_item_has(self):
        self.part["enters-when"]["marked"] = ["blessed"]
        self.assertEqual(self.problems(), ["shape/draft: is entered by an item marked blessed, and item.yaml has no such mark"])

    # A call that an earlier part's session answers

    def test_a_call_resumes_one_way(self):
        self.parked["resume"]["then"] = "reviewed"
        self.assertEqual(self.problems(), [
            "shape/draft: the outcome parked resumes into reviewed and at shape/decide; a call resumes one way"])
        del self.parked["resume"]["then"], self.parked["resume"]["at"]
        self.assertEqual(self.problems(), [
            "shape/draft: the outcome parked is resumed by the signal answered and does not say where: "
            "into an outcome of this gate, or at a part"])

    def test_a_call_resumes_at_a_part_where_an_assistant_hands_over_on_the_signal(self):
        self.parked["resume"]["at"] = "shape/draft"
        self.assertEqual(self.problems(), [
            "shape/draft: the outcome parked resumes at shape/draft, where nobody hands over on the signal answered"])

    def test_the_part_a_call_resumes_at_sends_the_item_back(self):
        self.decide["gate"]["outcomes"]["accepted"]["to"] = "shape/refine"
        self.assertEqual(self.problems(), [
            "shape/draft: the outcome parked resumes at shape/decide, and no outcome of commit-check advances the item to shape/draft"])

    def test_a_call_that_resumes_at_a_part_still_to_come_is_a_gap(self):
        self.shape["partial"] = True
        self.parked["resume"]["at"] = "shape/later"
        problems, gaps = model_check.consistency(self.model)
        self.assertEqual(problems, [])
        self.assertIn("shape/draft: the outcome parked resumes at shape/later, a part that is not modelled yet", gaps)

    def test_a_call_that_resumes_at_a_part_adds_no_outcome_to_its_gate(self):
        self.assertNotIn("then", self.parked["resume"])
        self.assertEqual(self.problems(), [])


class Refined(unittest.TestCase):
    """Shape's third part: the owner refines the reviewed draft in a session, and the reviewer
    of part two then reads the owner's version."""

    def setUp(self):
        model, problems = model_load.load_model(MODEL)
        self.assertEqual(problems, [])
        self.model = copy.deepcopy(model)
        self.decide, self.draft, self.part = self.model["stages"]["shape"]["parts"]
        self.session, self.reviewer = self.part["actors"]

    def problems(self):
        return model_check.consistency(self.model)[0]

    def test_two_parts_may_each_have_an_actor_of_one_name(self):
        self.assertEqual([a["name"] for a in self.decide["actors"]], ["owner-session"])
        self.assertEqual(self.session["name"], "owner-session")
        self.assertEqual((self.draft["actors"][2]["name"], self.reviewer["name"]), ("reviewer", "reviewer"))
        self.assertEqual(self.problems(), [])

    def test_one_prompt_in_two_parts_leaves_two_facts(self):
        self.assertEqual(self.draft["actors"][2]["prompt"], self.reviewer["prompt"])
        self.reviewer["leaves"] = "draft-review"
        self.assertIn("the fact draft-review is left twice: by reviewer (shape/draft) and by reviewer (shape/refine)", self.problems())

    def test_a_part_that_ran_names_its_run(self):
        del self.draft["evidence"]["run"]
        self.assertEqual(self.problems(), ["shape/draft: its evidence says it ran and names no run"])

    def test_a_part_that_never_ran_names_no_run(self):
        self.assertEqual(self.part["evidence"]["status"], "built")
        self.part["evidence"]["run"] = "1"
        self.assertEqual(self.problems(), ["shape/refine: its evidence names a run and says built; a part that ran says ran"])


class RepeatedActors(unittest.TestCase):
    """An actor may run a number of times and leave a list. No stage of this repository
    does yet, so the tests add a reviewer to Understand, which is right as built here."""

    def setUp(self):
        model, problems = model_load.load_model(MODEL)
        self.assertEqual(problems, [])
        self.model = copy.deepcopy(model)
        self.part = self.model["stages"]["understand"]["parts"][0]
        self.reviewer = {"name": "reviewer", "kind": "agent", "variants": ["codex", "claude"], "runs": "sandbox",
                         "times": "policy.review.reviewers", "caps": {"turns": 40, "usd": 1, "seconds": 900}, "tries": 2,
                         "prompt": "x.md", "result-schema": "x.schema.json", "reads": ["pins"], "leaves": "reviews"}
        self.part["actors"].append(self.reviewer)
        self.model["facts"]["facts"]["reviews"] = {"about": "What each reviewer found.", "many": True}
        self.table = {"by": "type", "behavior-change": 2, "defect": 1, "technical": 0}
        self.model["policy"]["review"] = {"reviewers": self.table}

    def problems(self):
        return model_check.consistency(self.model)[0]

    def test_a_reviewer_that_runs_by_the_items_type_is_consistent(self):
        self.assertEqual(self.problems(), [])

    def test_a_plain_number_is_a_count(self):
        self.model["policy"]["review"]["reviewers"] = 2
        self.assertEqual(self.problems(), [])

    def test_every_run_has_a_variant_of_its_own(self):
        """More runs than variants is refused (Prem, 20 December 2026)."""
        self.table["behavior-change"] = 3
        self.assertEqual(self.problems(), [
            "understand/main: reviewer runs up to 3 times and names 2 variants; it names a variant for every run"])
        self.model["policy"]["review"]["reviewers"] = 3
        self.assertEqual(self.problems(), [
            "understand/main: reviewer runs up to 3 times and names 2 variants; it names a variant for every run"])

    def test_an_actor_with_one_vendor_may_run_any_number_of_times(self):
        del self.reviewer["variants"]
        self.reviewer["vendor"] = "codex"
        self.model["policy"]["review"]["reviewers"] = 5
        self.assertEqual(self.problems(), [])

    def test_a_count_is_a_place_in_the_policy(self):
        self.reviewer["times"] = "policy.review.count"
        self.assertEqual(self.problems(), ["understand/main: reviewer runs policy.review.count times, which policy.json does not have"])

    def test_a_count_is_named_and_not_written_out(self):
        self.reviewer["times"] = "2"
        self.assertEqual(self.problems(), ["understand/main: reviewer runs 2 times; name a place in the policy, as policy.review.reviewers"])

    def test_a_count_is_a_whole_number_of_0_or_more(self):
        for value in (-1, 1.5, True, "two"):
            with self.subTest(value=value):
                self.model["policy"]["review"]["reviewers"] = value
                self.assertEqual(self.problems(), [
                    "understand/main: reviewer runs policy.review.reviewers times, which is not a whole number of 0 or more in policy.json"])

    def test_a_table_says_which_field_of_the_item_picks_the_count(self):
        del self.table["by"]
        self.assertEqual(self.problems(), [
            "understand/main: reviewer runs policy.review.reviewers times, a table with no \"by\" to say which field of the item picks the count"])

    def test_a_count_is_picked_by_tier_or_type(self):
        self.table["by"] = "colour"
        self.assertEqual(self.problems(), [
            "understand/main: reviewer runs policy.review.reviewers times, a table by colour; a count is picked by tier or by type"])

    def test_a_table_by_type_has_a_count_for_every_type(self):
        del self.table["technical"]
        self.assertEqual(self.problems(), ["understand/main: reviewer runs policy.review.reviewers times, a table with no count for the type technical"])

    def test_a_table_by_type_names_only_types_the_policy_has(self):
        self.table["refactor"] = 1
        self.assertEqual(self.problems(), [
            "understand/main: reviewer runs policy.review.reviewers times, a table with a count for refactor, which is no type in policy.json"])

    def test_each_count_of_a_table_is_a_whole_number_of_0_or_more(self):
        self.table["defect"] = "many"
        self.assertEqual(self.problems(), [
            "understand/main: reviewer runs policy.review.reviewers times, a table whose count for defect is not a whole number of 0 or more"])

    def test_a_table_of_zeros_means_the_actor_never_runs(self):
        self.table.update({"behavior-change": 0, "defect": 0})
        self.assertEqual(self.problems(), ["understand/main: reviewer runs policy.review.reviewers times, a table that is 0 for every type, so it never runs"])

    def test_a_table_by_tier_needs_the_policy_to_name_its_tiers(self):
        self.model["policy"]["review"]["reviewers"] = {"by": "tier", "bounded": 1, "material": 2}
        self.assertEqual(self.problems(), ["understand/main: reviewer runs policy.review.reviewers times, a table by tier, and policy.json names no tiers"])
        self.model["policy"]["tiers"] = {"bounded": {}, "material": {}}
        self.assertEqual(self.problems(), [])

    def test_an_actor_that_runs_several_times_leaves_a_list(self):
        del self.model["facts"]["facts"]["reviews"]["many"]
        self.assertEqual(self.problems(), [
            "understand/main: reviewer runs a number of times and leaves reviews, which facts.yaml does not mark as many"])

    def test_a_list_is_left_by_an_actor_that_runs_several_times(self):
        self.model["facts"]["facts"]["pin-report"]["many"] = True
        self.assertEqual(self.problems(), ["understand/main: mutation-sensor runs once and leaves pin-report, which facts.yaml marks as many"])

    def test_variants_are_for_an_actor_that_runs_a_number_of_times(self):
        del self.reviewer["times"]
        self.assertIn("understand/main: reviewer has variants and runs once; variants are for an actor with times", self.problems())

    def test_an_agent_names_a_vendor_or_variants(self):
        self.reviewer["vendor"] = "codex"
        self.assertEqual(self.problems(), ["understand/main: reviewer names a vendor and variants; it names one or the other"])

    def test_an_agent_that_runs_several_times_may_keep_one_vendor(self):
        del self.reviewer["variants"]
        self.reviewer["vendor"] = "codex"
        self.assertEqual(self.problems(), [])

    def test_a_job_may_run_a_number_of_times_and_has_no_variants(self):
        job = {"name": "scanner", "kind": "job", "runs": "host", "times": "policy.review.reviewers", "reads": ["pins"], "leaves": "reviews"}
        self.part["actors"][-1] = job
        self.assertEqual(self.problems(), [])
        job["variants"] = ["claude"]
        self.assertEqual(self.problems(), ["understand/main: scanner is a job and calls no model; it has variants"])


class ParallelParts(unittest.TestCase):
    """An advance may go to several parts of a stage, and a part may wait for several. No
    stage of this repository does yet, so the tests give Understand a fork and a join."""

    def part(self, name, starts, to, fact, publish=None):
        self.model["facts"]["facts"][fact] = {"about": f"What {name} found."}
        self.model["rules"]["rules"][f"{name}-holds"] = {"about": "It holds.", "reads": [fact], "returns": ["advance"], "script": "lib/x.py"}
        advance = {"kind": "advance", "to": to}
        if publish:
            advance["effects"] = [{"publish": publish}]
        return {"part": name, "starts-on": {"advance-from": starts}, "enters-when": {"stage": "understand"},
                "actors": [{"name": f"{name}-check", "kind": "job", "runs": "host", "reads": ["pins"], "leaves": fact}],
                "gate": {"name": f"{name}-gate", "rule": f"{name}-holds", "reads": [fact], "outcomes": {"advance": advance}}}

    def setUp(self):
        model, problems = model_load.load_model(MODEL)
        self.assertEqual(problems, [])
        self.model = copy.deepcopy(model)
        parts = self.model["stages"]["understand"]["parts"]
        self.main = parts[0]
        self.advance = self.main["gate"]["outcomes"]["advance"]
        self.advance["to"] = ["understand/security", "understand/architecture"]
        self.security = self.part("security", "understand/main", "understand/joined", "security-notes", "security-notes")
        self.architecture = self.part("architecture", "understand/main", "understand/joined", "architecture-notes", "architecture-notes")
        self.joined = self.part("joined", ["understand/security", "understand/architecture"], "shape", "summary")
        self.joined["actors"][0]["reads"] = ["security-notes", "architecture-notes"]
        parts += [self.security, self.architecture, self.joined]

    def problems(self):
        return model_check.consistency(self.model)[0]

    def test_a_fork_and_its_join_in_one_stage_are_consistent(self):
        self.assertEqual(self.problems(), [])

    def test_a_fork_names_parts_that_are_there(self):
        self.advance["to"] = ["understand/security", "understand/nowhere"]
        self.assertEqual(self.problems(), ["understand/main: the outcome advance goes to understand/nowhere, and understand has no such part"])

    def test_a_fork_names_at_least_two_parts(self):
        self.advance["to"] = ["understand/security"]
        self.assertEqual(self.problems(), ["understand/main: the outcome advance forks to one part; name it without a list"])

    def test_a_fork_names_a_part_once(self):
        self.advance["to"] = ["understand/security", "understand/security", "understand/architecture"]
        self.assertEqual(self.problems(), ["understand/main: the outcome advance forks to understand/security twice"])

    def test_a_fork_names_parts_and_not_a_stage(self):
        self.advance["to"] = ["understand/security", "shape"]
        self.assertEqual(self.problems(), ["understand/main: the outcome advance forks to shape, which is a stage; a fork names parts of its own stage"])

    def test_a_fork_stays_in_its_stage(self):
        self.advance["to"] = ["understand/security", "shape/decide"]
        self.assertEqual(self.problems(), [
            "understand/main: the outcome advance forks to shape/decide, which is in another stage; a fork and its join sit in one stage"])

    def test_a_join_names_parts_that_are_there(self):
        self.joined["starts-on"]["advance-from"] = ["understand/security", "understand/nowhere"]
        self.assertEqual(self.problems(), ["understand/joined: starts on an advance from understand/nowhere, and understand has no such part"])

    def test_a_join_names_at_least_two_parts(self):
        self.joined["starts-on"]["advance-from"] = ["understand/security"]
        self.assertEqual(self.problems(), ["understand/joined: joins one part; name it without a list"])

    def test_a_join_names_a_part_once(self):
        self.joined["starts-on"]["advance-from"] = ["understand/security", "understand/architecture", "understand/security"]
        self.assertEqual(self.problems(), ["understand/joined: joins understand/security twice"])

    def test_a_join_stays_in_its_stage(self):
        self.joined["starts-on"]["advance-from"] = ["understand/security", "intake/main"]
        self.assertEqual(self.problems(), [
            "understand/joined: joins intake/main, which is in another stage; a fork and its join sit in one stage"])

    def test_a_join_names_parts_and_not_a_stage(self):
        self.joined["starts-on"]["advance-from"] = ["understand/security", "intake"]
        self.assertEqual(self.problems(), ["understand/joined: joins intake, which is a stage; a join names parts of its own stage"])

    def test_parts_side_by_side_publish_different_facts(self):
        self.architecture["gate"]["outcomes"]["advance"]["effects"] = [{"publish": "security-notes"}]
        self.assertEqual(self.problems(), ["understand/security and understand/architecture run side by side and both publish security-notes"])

    def test_a_part_does_not_read_what_a_part_beside_it_leaves(self):
        self.architecture["actors"][0]["reads"] = ["security-notes"]
        self.assertEqual(self.problems(), [
            "understand/architecture: architecture-check reads security-notes, which security-check leaves in understand/security, "
            "and the two parts run side by side"])

    def test_a_return_names_one_actor_and_not_a_list(self):
        self.main["gate"]["outcomes"]["return"]["to"] = ["pin-agent", "mutation-sensor"]
        self.assertEqual(self.problems(), ["understand/main: the outcome return goes back to pin-agent and mutation-sensor; a return names one actor"])

    def test_an_advance_to_one_part_names_a_part_that_is_there(self):
        self.security["gate"]["outcomes"]["advance"]["to"] = "understand/nowhere"
        self.assertEqual(self.problems(), ["understand/security: the outcome advance goes to understand/nowhere, and understand has no such part"])

    def test_a_start_on_one_part_names_a_part_that_is_there(self):
        self.security["starts-on"]["advance-from"] = "understand/nowhere"
        self.assertEqual(self.problems(), ["understand/security: starts on an advance from understand/nowhere, and understand has no such part"])


class CommandLine(unittest.TestCase):
    def run_check(self, folder):
        return subprocess.run([sys.executable, "-B", os.path.join(LINE, "lib", "model_check.py"), folder],
                              capture_output=True, text=True)

    def test_a_consistent_model_exits_0_and_says_what_is_not_modelled_yet(self):
        p = self.run_check(MODEL)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.assertEqual(p.stdout.splitlines(), ["The model is consistent: 3 stages, 11 actors, 12 facts, 7 rules.",
                                                 "Built and never run: shape/refine."])

    def test_what_is_not_modelled_yet_is_listed_and_does_not_fail(self):
        folder = self.copy_of_the_model()
        path = os.path.join(folder, "stages", "shape.yaml")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        with open(path, "w", encoding="utf-8") as f:
            f.write(text.replace("\nstage: shape\n", "\nstage: shape\npartial: true\n"))
        p = self.run_check(folder)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.assertEqual(p.stdout.splitlines()[1:], ["Built and never run: shape/refine.", "Not modelled yet:",
                                                     "  shape is modelled in part: its stage file says partial"])

    def copy_of_the_model(self):
        line = os.path.join(tempfile.mkdtemp(), "line")
        os.makedirs(line)
        shutil.copytree(MODEL, os.path.join(line, "model"))
        shutil.copy(os.path.join(LINE, "policy.json"), line)
        shutil.copy(os.path.join(LINE, "people.json"), line)
        return os.path.join(line, "model")

    def test_a_model_with_a_problem_exits_1_and_names_it(self):
        folder = self.copy_of_the_model()
        path = os.path.join(folder, "stages", "understand.yaml")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        with open(path, "w", encoding="utf-8") as f:
            f.write(text.replace("runs: none", "runs: host"))
        p = self.run_check(folder)
        self.assertEqual(p.returncode, 1)
        self.assertEqual(p.stdout.splitlines(), [
            "understand/main: pin-agent is an agent and holds a key, so it runs none or sandbox; it says host"])

    def test_a_model_that_does_not_load_exits_1_with_the_loaders_problems(self):
        folder = self.copy_of_the_model()
        os.remove(os.path.join(folder, "line.yaml"))
        p = self.run_check(folder)
        self.assertEqual((p.returncode, p.stdout.splitlines()), (1, ["line.yaml: no such file"]))

    def test_no_folder_given_exits_2_with_the_usage(self):
        p = subprocess.run([sys.executable, "-B", os.path.join(LINE, "lib", "model_check.py")], capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)
        self.assertIn("model_check.py <model dir> [--against <workflows dir>]", p.stderr)


if __name__ == "__main__":
    unittest.main()
