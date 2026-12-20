"""Tests of the model's rules against the scripts that decide. Run from the repository's root:

  python3 -B -m unittest discover -s .github/line/tests -v

rules.yaml says what each rule returns and names the script that decides. These tests run
the line's own tests, test_line.py, once more, and record what each rule's script prints
there and the effects it writes. Every outcome a script prints is one its rule returns,
and every outcome a rule returns is printed in some test of the line. The labels a script
sets, and whether it assigns an owner, are what the model's outcome and the binding's
labels say. No network, no key and no model.
"""
import contextlib
import copy
import importlib
import io
import json
import os
import sys
import unittest

LINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(LINE, "lib"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import model_check  # noqa: E402
import model_conform  # noqa: E402
import model_load  # noqa: E402
import test_line  # noqa: E402

MODEL = os.path.join(LINE, "model")


def printed_by_the_lines_tests(rules):
    """({rule: [the first word each run of its script printed]}, {rule: [(that word, the effects it wrote)]}),
    from one run of test_line.py. A script writes its effects to its last argument: a file, or a
    folder that then holds effects.json."""
    seen, wrote, real = {name: [] for name in rules}, {name: [] for name in rules}, {}

    def recording(name, main):
        def run(argv):
            out, outer = io.StringIO(), sys.stdout
            with contextlib.redirect_stdout(out):
                code = main(argv)
            outer.write(out.getvalue())
            if code == 0 and out.getvalue().split():
                seen[name].append(out.getvalue().split()[0])
                path = os.path.join(argv[-1], "effects.json") if os.path.isdir(argv[-1]) else argv[-1]
                if os.path.isfile(path):
                    with open(path, encoding="utf-8") as f:
                        wrote[name].append((out.getvalue().strip().split("\n")[0], json.load(f)))
            return code
        return run

    for name, rule in rules.items():
        module = importlib.import_module(os.path.splitext(os.path.basename(rule["script"]))[0])
        real[name] = (module, module.main)
        module.main = recording(name, module.main)
    try:
        suite = unittest.defaultTestLoader.loadTestsFromModule(test_line)
        result = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
    finally:
        for module, main in real.values():
            module.main = main
    return seen, wrote, result


class RulesAndTheirScripts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        model, problems = model_load.load_model(MODEL)
        assert problems == [], problems
        cls.model, cls.rules = model, model["rules"]["rules"]
        cls.seen, cls.wrote, cls.result = printed_by_the_lines_tests(cls.rules)

    def test_the_lines_tests_pass_while_they_are_recorded(self):
        self.assertTrue(self.result.wasSuccessful())
        self.assertGreater(self.result.testsRun, 100)

    def test_the_lines_tests_run_the_script_of_every_rule(self):
        self.assertEqual([name for name, words in self.seen.items() if not words], [])

    def test_a_script_prints_only_outcomes_its_rule_returns(self):
        for name, rule in self.rules.items():
            with self.subTest(rule=name):
                strange = sorted({w for w in self.seen[name] if model_check.outcome_printed(rule, w) not in rule["returns"]})
                self.assertEqual(strange, [])

    def test_every_outcome_a_rule_returns_is_printed_in_some_test_of_the_line(self):
        for name, rule in self.rules.items():
            with self.subTest(rule=name):
                reached = {model_check.outcome_printed(rule, w) for w in self.seen[name]}
                self.assertEqual([o for o in rule["returns"] if o not in reached], [])


    def test_every_run_of_a_rules_script_wrote_its_effects(self):
        self.assertEqual({name: len(words) for name, words in self.seen.items()},
                         {name: len(runs) for name, runs in self.wrote.items()})

    def test_the_labels_a_script_sets_are_the_ones_the_model_says(self):
        for name, rule in self.rules.items():
            with self.subTest(rule=name):
                found = []
                for line, effects in self.wrote[name]:
                    outcome = model_check.outcome_printed(rule, line.split()[0])
                    for problem in model_conform.effects_problems(self.model, name, outcome, effects):
                        if f"{line}: {problem}" not in found:
                            found.append(f"{line}: {problem}")
                self.assertEqual(found, [])


class EffectsTheModelExpects(unittest.TestCase):
    """What an outcome does to the item's labels and its owner, from the stage file and the binding."""

    def setUp(self):
        model, problems = model_load.load_model(MODEL)
        self.assertEqual(problems, [])
        self.model = copy.deepcopy(model)

    def expected(self, rule, outcome):
        return model_conform.effects_expected(self.model, rule, outcome)

    def test_an_advance_to_another_stage_changes_the_stage_label(self):
        self.assertEqual(self.expected("pins-hold", "advance"),
                         {"add": ["stage:shape"], "one-of": [], "remove": ["stage:understand"], "assign": False})

    def test_an_advance_within_a_stage_keeps_the_stage_label_and_a_mark_adds_one(self):
        self.assertEqual(self.expected("draft-holds", "reviewed"),
                         {"add": ["draft-reviewed"], "one-of": [], "remove": [], "assign": False})

    def test_a_stuck_item_gets_the_stuck_label_and_a_return_to_an_actor_none(self):
        self.assertEqual(self.expected("draft-holds", "stuck"), {"add": ["stuck"], "one-of": [], "remove": [], "assign": False})
        self.assertEqual(self.expected("draft-holds", "return"), {"add": [], "one-of": [], "remove": [], "assign": False})

    def test_a_call_adds_the_label_of_the_role_called(self):
        self.assertEqual(self.expected("draft-holds", "parked"),
                         {"add": ["parked"], "one-of": [], "remove": ["answered"], "assign": False})
        self.assertEqual(self.expected("admission", "called"),
                         {"add": [], "one-of": ["called:product-owner", "called:tech-lead"], "remove": [], "assign": False})

    def test_a_return_to_a_person_by_a_gates_rule_shows_as_returned(self):
        self.assertEqual(self.expected("admission", "returned"), {"add": ["returned"], "one-of": [], "remove": [], "assign": False})

    def test_a_return_to_the_person_who_handed_over_takes_their_signal_back(self):
        self.assertEqual(self.expected("spec-holds", "returned"), {"add": [], "one-of": [], "remove": ["ready"], "assign": False})
        self.assertEqual(self.expected("decisions-hold", "refused"), {"add": [], "one-of": [], "remove": ["answered"], "assign": False})

    def test_a_return_to_a_person_who_handed_over_by_hand_takes_their_signal_back_too(self):
        person = self.model["stages"]["shape"]["parts"][0]["actors"][0]
        person["kind"] = "person"
        del person["skill"], person["may-write"]
        self.assertEqual(self.expected("decisions-hold", "refused"), {"add": [], "one-of": [], "remove": ["answered"], "assign": False})
        self.assertEqual(self.expected("decisions-hold", "accepted"), {"add": [], "one-of": [], "remove": [], "assign": False})

    def test_a_mark_that_is_the_signals_own_label_is_already_set(self):
        self.assertEqual(self.expected("decisions-hold", "accepted"), {"add": [], "one-of": [], "remove": [], "assign": False})

    def test_a_signal_that_resumes_a_call_does_what_the_outcome_it_resumes_into_does(self):
        self.assertEqual(self.expected("admit-role", "accepted"),
                         {"add": ["admitted", "stage:understand"], "one-of": [], "remove": ["stage:intake"], "assign": True})
        self.assertEqual(self.expected("admit-role", "refused"), {"add": [], "one-of": [], "remove": ["admit"], "assign": False})

    def test_a_signal_a_session_hands_over_on_changes_nothing_until_the_gate(self):
        self.assertEqual(self.expected("spec-ready", "accepted"), {"add": [], "one-of": [], "remove": [], "assign": False})
        self.assertEqual(self.expected("spec-ready", "refused"), {"add": [], "one-of": [], "remove": ["ready"], "assign": False})

    def test_what_a_script_wrote_is_held_to_what_is_expected(self):
        problems = lambda effects: model_conform.effects_problems(self.model, "pins-hold", "advance", effects)  # noqa: E731
        good = {"add": ["stage:shape"], "remove": ["stuck", "stage:understand"], "assign": []}
        self.assertEqual(problems(good), [])
        self.assertEqual(problems({**good, "add": ["stage:shape", "admitted"]}),
                         ["the outcome advance adds admitted, and the model says it adds stage:shape"])
        self.assertEqual(problems({**good, "add": []}), ["the outcome advance adds nothing, and the model says it adds stage:shape"])
        self.assertEqual(problems({**good, "remove": ["stuck"]}),
                         ["the outcome advance does not remove stage:understand, and the model says it does"])
        self.assertEqual(problems({**good, "assign": ["pat"]}),
                         ["the outcome advance assigns an owner, and the model's outcome has no assign-owner"])
        called = lambda add: model_conform.effects_problems(self.model, "admission", "called", {"add": add, "remove": [], "assign": []})  # noqa: E731
        self.assertEqual(called(["called:tech-lead"]), [])
        self.assertEqual(called([]), ["the outcome called adds nothing, and the model says it adds one of called:product-owner and called:tech-lead"])


class WhatAScriptPrints(unittest.TestCase):
    def setUp(self):
        model, problems = model_load.load_model(MODEL)
        self.assertEqual(problems, [])
        self.model = copy.deepcopy(model)
        self.rules = self.model["rules"]["rules"]

    def problems(self):
        return model_check.consistency(self.model)[0]

    def test_a_script_prints_its_outcome_by_name_unless_the_rule_says_otherwise(self):
        self.assertNotIn("prints", self.rules["admission"])
        self.assertEqual(model_check.outcome_printed(self.rules["admission"], "outcome=called"), "called")
        self.assertIsNone(model_check.outcome_printed(self.rules["admission"], "passed=yes"))

    def test_a_rule_may_say_what_its_script_prints_for_each_outcome(self):
        rule = self.rules["decisions-hold"]
        self.assertEqual(rule["prints"], {"passed=yes": "accepted", "passed=no": "refused"})
        self.assertEqual(model_check.outcome_printed(rule, "passed=yes"), "accepted")
        self.assertEqual(model_check.outcome_printed(rule, "passed=no"), "refused")
        self.assertIsNone(model_check.outcome_printed(rule, "outcome=accepted"))

    def test_a_rule_that_accepts_a_signal_returns_accepted_and_refused(self):
        self.rules["spec-ready"]["returns"] = ["passed", "failed"]
        self.rules["spec-ready"]["prints"] = {"passed=yes": "passed", "passed=no": "failed"}
        self.assertEqual(self.problems(), [
            "item.yaml: the signal ready is accepted by the rule spec-ready, which returns passed and failed; "
            "a rule that accepts a signal returns accepted and refused"])

    def test_what_a_script_prints_covers_the_outcomes_the_rule_returns_each_once(self):
        self.rules["decisions-hold"]["prints"] = {"passed=yes": "accepted"}
        self.assertEqual(self.problems(), [
            "rules.yaml: decisions-hold says what its script prints for accepted, and it returns accepted and refused"])
        self.rules["decisions-hold"]["prints"] = {"passed=yes": "accepted", "passed=no": "accepted", "passed=maybe": "refused"}
        self.assertEqual(self.problems(), [
            "rules.yaml: decisions-hold says its script prints accepted in two ways; an outcome is printed one way"])


if __name__ == "__main__":
    unittest.main()
