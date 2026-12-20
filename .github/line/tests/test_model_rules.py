"""Tests of the model's rules against the scripts that decide. Run from the repository's root:

  python3 -B -m unittest discover -s .github/line/tests -v

rules.yaml says what each rule returns and names the script that decides. These tests run
the line's own tests, test_line.py, once more, and record what each rule's script prints
there. Every outcome a script prints is one its rule returns, and every outcome a rule
returns is printed in some test of the line. No network, no key and no model.
"""
import contextlib
import copy
import importlib
import io
import os
import sys
import unittest

LINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(LINE, "lib"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import model_check  # noqa: E402
import model_load  # noqa: E402
import test_line  # noqa: E402

MODEL = os.path.join(LINE, "model")


def printed_by_the_lines_tests(rules):
    """{rule: [the first word each run of its script printed]}, from one run of test_line.py."""
    seen, real = {name: [] for name in rules}, {}

    def recording(name, main):
        def run(argv):
            out, outer = io.StringIO(), sys.stdout
            with contextlib.redirect_stdout(out):
                code = main(argv)
            outer.write(out.getvalue())
            if code == 0 and out.getvalue().split():
                seen[name].append(out.getvalue().split()[0])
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
    return seen, result


class RulesAndTheirScripts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        model, problems = model_load.load_model(MODEL)
        assert problems == [], problems
        cls.rules = model["rules"]["rules"]
        cls.seen, cls.result = printed_by_the_lines_tests(cls.rules)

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

    def test_what_a_script_prints_covers_the_outcomes_the_rule_returns_each_once(self):
        self.rules["decisions-hold"]["prints"] = {"passed=yes": "accepted"}
        self.assertEqual(self.problems(), [
            "rules.yaml: decisions-hold says what its script prints for accepted, and it returns accepted and refused"])
        self.rules["decisions-hold"]["prints"] = {"passed=yes": "accepted", "passed=no": "accepted", "passed=maybe": "refused"}
        self.assertEqual(self.problems(), [
            "rules.yaml: decisions-hold says its script prints accepted in two ways; an outcome is printed one way"])


if __name__ == "__main__":
    unittest.main()
