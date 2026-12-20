"""Tests of the line's model: the loader, and later the checks. Run from the repository's root:

  python3 -B -m unittest discover -s .github/line/tests -v

They need no network, no key and no model. They need PyYAML.
"""
import copy
import json
import os
import shutil
import sys
import tempfile
import unittest

LINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(LINE, "lib"))

import model_load  # noqa: E402

MODEL = os.path.join(LINE, "model")


def schema(name):
    with open(os.path.join(MODEL, "schema", name + ".schema.json"), encoding="utf-8") as f:
        return json.load(f)


class ReadYaml(unittest.TestCase):
    """A model file is YAML that holds only what JSON can hold, written one way."""

    def test_a_plain_file_loads_as_maps_lists_and_text(self):
        data, problems = model_load.read_yaml("stage: understand\nparts:\n  - part: main\n    tries: 2\n")
        self.assertEqual(problems, [])
        self.assertEqual(data, {"stage": "understand", "parts": [{"part": "main", "tries": 2}]})

    def test_a_comment_is_not_data(self):
        data, problems = model_load.read_yaml("# why this stage exists\nstage: understand  # the second stage\n")
        self.assertEqual((data, problems), ({"stage": "understand"}, []))

    def test_an_anchor_is_refused(self):
        data, problems = model_load.read_yaml("a: 1\nb: &x 2\n")
        self.assertIsNone(data)
        self.assertEqual(problems, ["line 2: an anchor (&x) is not allowed"])

    def test_an_alias_is_refused(self):
        _, problems = model_load.read_yaml("a: &x 1\nb: *x\n")
        self.assertIn("line 2: an alias (*x) is not allowed", problems)

    def test_a_merge_key_is_refused(self):
        data, problems = model_load.read_yaml("base:\n  a: 1\nother:\n  <<: {a: 2}\n")
        self.assertIsNone(data)
        self.assertEqual(problems, ["line 4: a merge key (<<) is not allowed"])

    def test_a_duplicate_key_is_refused(self):
        data, problems = model_load.read_yaml("a: 1\nb: 2\na: 3\n")
        self.assertIsNone(data)
        self.assertEqual(problems, ["line 3: the key 'a' is already on line 1"])

    def test_the_same_key_in_two_maps_is_not_a_duplicate(self):
        data, problems = model_load.read_yaml("one:\n  name: a\ntwo:\n  name: b\n")
        self.assertEqual(problems, [])
        self.assertEqual(data["two"], {"name": "b"})

    def test_a_key_yaml_reads_as_a_boolean_is_refused(self):
        data, problems = model_load.read_yaml("on: push\n")
        self.assertIsNone(data)
        self.assertEqual(problems, ["line 1: the key 'on' reads as true or false, and a key is text; quote it"])

    def test_a_key_yaml_reads_as_a_number_is_refused(self):
        _, problems = model_load.read_yaml("1: first\n")
        self.assertEqual(problems, ["line 1: the key '1' reads as a number, and a key is text; quote it"])

    def test_a_value_yaml_reads_as_a_date_is_refused(self):
        data, problems = model_load.read_yaml("stage: understand\nsince: 2026-12-19\n")
        self.assertIsNone(data)
        self.assertEqual(problems, ["line 2: the value '2026-12-19' reads as a date, which JSON cannot hold; quote it"])

    def test_a_quoted_date_is_text(self):
        data, problems = model_load.read_yaml("since: '2026-12-19'\n")
        self.assertEqual((data, problems), ({"since": "2026-12-19"}, []))

    def test_a_number_json_cannot_hold_is_refused(self):
        _, problems = model_load.read_yaml("limit: .inf\n")
        self.assertEqual(problems, ["line 1: the value '.inf' is a number JSON cannot hold"])

    def test_a_number_written_as_json_does_not_write_it_is_refused(self):
        for written in ("010", "0x1F", "1:30", "1_000"):
            with self.subTest(written=written):
                self.assertEqual(model_load.read_yaml(f"seconds: {written}\n"), (None, [
                    f"line 1: the value '{written}' reads as a number, written as JSON does not write one; "
                    "write it in plain digits, or quote it"]))

    def test_a_number_in_plain_digits_loads(self):
        data, problems = model_load.read_yaml("turns: 80\nusd: 0.5\ndelta: -3\n")
        self.assertEqual((data, problems), ({"turns": 80, "usd": 0.5, "delta": -3}, []))

    def test_a_tag_is_refused(self):
        _, problems = model_load.read_yaml("a: !!binary aGk=\n")
        self.assertEqual(problems, ["line 1: the value 'aGk=' reads as binary, which JSON cannot hold; quote it"])

    def test_a_syntax_error_is_a_problem_and_not_an_exception(self):
        data, problems = model_load.read_yaml("a: [1, 2\nb: 3\n")
        self.assertIsNone(data)
        self.assertEqual(len(problems), 1)
        self.assertRegex(problems[0], r"^line \d+: not YAML: ")

    def test_two_documents_are_refused(self):
        data, problems = model_load.read_yaml("a: 1\n---\nb: 2\n")
        self.assertIsNone(data)
        self.assertEqual(problems, ["line 2: a second document starts here; a model file holds one"])

    def test_an_empty_file_is_refused(self):
        self.assertEqual(model_load.read_yaml("# only a comment\n"), (None, ["the file holds no data"]))

    def test_every_problem_is_reported_and_not_only_the_first(self):
        _, problems = model_load.read_yaml("a: 1\na: 2\non: x\n")
        self.assertEqual(len(problems), 2)


SCHEMA = {
    "type": "object",
    "required": ["stage", "caps"],
    "properties": {
        "stage": {"type": "string", "enum": ["intake", "understand"]},
        "caps": {"type": "object", "required": ["turns"],
                 "properties": {"turns": {"type": "integer"}, "usd": {"type": "number"}}},
        "reads": {"type": "array", "items": {"type": "string"}},
        "attended": {"type": "boolean"},
        "outcomes": {"type": "object",
                     "additionalProperties": {"type": "object", "required": ["kind"],
                                              "properties": {"kind": {"type": "string"}}}},
    },
}
GOOD = {"stage": "understand", "caps": {"turns": 80, "usd": 0.5}, "reads": ["item"], "attended": False,
        "outcomes": {"advance": {"kind": "advance"}, "stuck": {"kind": "stuck"}}}


class SchemaProblems(unittest.TestCase):
    """The small reading of JSON Schema that a model file is held to."""

    def problems(self, **changes):
        return model_load.schema_problems({**GOOD, **changes}, SCHEMA, "stage")

    def test_a_value_that_fits_has_no_problem(self):
        self.assertEqual(self.problems(), [])

    def test_a_missing_key_is_named(self):
        value = {k: v for k, v in GOOD.items() if k != "caps"}
        self.assertEqual(model_load.schema_problems(value, SCHEMA, "stage"), ["stage: missing key caps"])

    def test_an_unknown_key_is_named(self):
        self.assertEqual(self.problems(colour="red"), ["stage: unknown key colour"])

    def test_text_outside_its_list_is_named(self):
        self.assertEqual(self.problems(stage="shape"), ["stage.stage: 'shape' is not one of ['intake', 'understand']"])

    def test_text_where_a_whole_number_belongs(self):
        self.assertEqual(self.problems(caps={"turns": "80"}), ["stage.caps.turns is not a whole number"])

    def test_true_is_not_a_whole_number(self):
        self.assertEqual(self.problems(caps={"turns": True}), ["stage.caps.turns is not a whole number"])

    def test_a_number_may_have_a_fraction_and_text_is_not_a_number(self):
        self.assertEqual(self.problems(caps={"turns": 1, "usd": "3"}), ["stage.caps.usd is not a number"])

    def test_empty_text_is_refused(self):
        self.assertEqual(self.problems(reads=["item", " "]), ["stage.reads[2] is empty"])

    def test_each_entry_of_a_list_is_checked(self):
        self.assertEqual(self.problems(reads=["item", 3]), ["stage.reads[2] is not text"])

    def test_a_list_where_a_map_belongs(self):
        self.assertEqual(self.problems(caps=[80]), ["stage.caps is not a map"])

    def test_a_map_where_a_list_belongs(self):
        self.assertEqual(self.problems(reads={"a": 1}), ["stage.reads is not a list"])

    def test_text_where_true_or_false_belongs(self):
        self.assertEqual(self.problems(attended="no"), ["stage.attended is not true or false"])

    def test_a_map_with_free_keys_holds_each_value_to_one_schema(self):
        self.assertEqual(self.problems(outcomes={"advance": {"kind": "advance"}, "odd": {"to": "shape"}}),
                         ["stage.outcomes.odd: missing key kind", "stage.outcomes.odd: unknown key to"])

    def test_a_value_may_be_one_of_two_types(self):
        either = {"type": ["string", "array"], "items": {"type": "string"}}
        self.assertEqual(model_load.schema_problems("shape", either, "to"), [])
        self.assertEqual(model_load.schema_problems(["design/a", "design/b"], either, "to"), [])

    def test_a_value_of_neither_type_is_named_with_both(self):
        either = {"type": ["string", "array"], "items": {"type": "string"}}
        self.assertEqual(model_load.schema_problems(3, either, "to"), ["to is not text or a list"])

    def test_a_list_of_the_second_type_still_has_its_entries_checked(self):
        either = {"type": ["string", "array"], "items": {"type": "string"}}
        self.assertEqual(model_load.schema_problems(["design/a", 7], either, "to"), ["to[2] is not text"])

    def test_a_schema_with_a_type_this_check_does_not_read_fails_closed(self):
        self.assertEqual(model_load.schema_problems("x", {"type": "null"}, "v"),
                         ["v: the schema names no type this check reads"])


class LoadFile(unittest.TestCase):
    def write(self, text):
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, "understand.yaml")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def test_a_good_file_loads(self):
        path = self.write("stage: understand\ncaps:\n  turns: 80\n")
        self.assertEqual(model_load.load_file(path, SCHEMA), ({"stage": "understand", "caps": {"turns": 80}}, []))

    def test_every_problem_names_the_file(self):
        path = self.write("stage: understand\nstage: intake\n")
        data, problems = model_load.load_file(path, SCHEMA)
        self.assertIsNone(data)
        self.assertEqual(problems, ["understand.yaml: line 2: the key 'stage' is already on line 1"])

    def test_a_file_that_loads_is_then_held_to_its_schema(self):
        path = self.write("stage: understand\n")
        data, problems = model_load.load_file(path, SCHEMA)
        self.assertIsNone(data)
        self.assertEqual(problems, ["understand.yaml: missing key caps"])

    def test_a_problem_deep_in_the_file_is_named_by_its_path_from_the_top(self):
        path = self.write("stage: understand\ncaps:\n  turns: many\n")
        self.assertEqual(model_load.load_file(path, SCHEMA)[1], ["understand.yaml: caps.turns is not a whole number"])

    def test_a_file_that_is_a_list_at_the_top_is_named_as_the_file(self):
        path = self.write("- stage: understand\n")
        self.assertEqual(model_load.load_file(path, SCHEMA)[1], ["understand.yaml: the file is not a map"])

    def test_a_file_that_is_not_there_is_a_problem(self):
        data, problems = model_load.load_file(os.path.join(tempfile.mkdtemp(), "shape.yaml"), SCHEMA)
        self.assertIsNone(data)
        self.assertEqual(problems, ["shape.yaml: no such file"])

    def test_a_file_that_is_not_utf8_text_is_a_problem_and_not_an_exception(self):
        path = os.path.join(tempfile.mkdtemp(), "intake.yaml")
        with open(path, "wb") as f:
            f.write(b"stage: caf\xe9\n")
        self.assertEqual(model_load.load_file(path, SCHEMA), (None, ["intake.yaml: not UTF-8 text"]))

    def test_a_file_with_no_schema_given_is_only_read(self):
        path = self.write("anything: goes\n")
        self.assertEqual(model_load.load_file(path), ({"anything": "goes"}, []))


class StageSchema(unittest.TestCase):
    """What a stage file may say. Each test breaks one thing in Understand, which is right as written."""

    def problems(self, change=lambda stage: None):
        stage, problems = model_load.load_file(os.path.join(MODEL, "stages", "understand.yaml"))
        self.assertEqual(problems, [])
        stage = copy.deepcopy(stage)
        change(stage)
        return model_load.schema_problems(stage, schema("stage"), "")

    def test_understand_as_written_fits(self):
        self.assertEqual(self.problems(), [])

    def test_an_actor_is_a_person_an_assistant_an_agent_or_a_job(self):
        def change(stage):
            stage["parts"][0]["actors"][0]["kind"] = "robot"
        self.assertEqual(self.problems(change), [
            "parts[1].actors[1].kind: 'robot' is not one of ['person', 'assistant', 'agent', 'job']"])

    def test_an_actor_runs_nothing_or_in_a_sandbox_or_on_the_host(self):
        def change(stage):
            stage["parts"][0]["actors"][0]["runs"] = "anywhere"
        self.assertEqual(self.problems(change), [
            "parts[1].actors[1].runs: 'anywhere' is not one of ['none', 'sandbox', 'host']"])

    def test_an_actor_has_a_name_and_a_kind(self):
        def change(stage):
            del stage["parts"][0]["actors"][1]["kind"]
        self.assertEqual(self.problems(change), ["parts[1].actors[2]: missing key kind"])

    def test_a_key_the_schema_does_not_name_is_refused_on_an_actor(self):
        def change(stage):
            stage["parts"][0]["actors"][0]["temperature"] = "low"
        self.assertEqual(self.problems(change), ["parts[1].actors[1]: unknown key temperature"])

    def test_a_cap_is_a_number_and_not_text(self):
        def change(stage):
            stage["parts"][0]["actors"][0]["caps"]["turns"] = "80"
        self.assertEqual(self.problems(change), ["parts[1].actors[1].caps.turns is not a whole number"])

    def test_a_part_has_a_gate(self):
        def change(stage):
            del stage["parts"][0]["gate"]
        self.assertEqual(self.problems(change), ["parts[1]: missing key gate"])

    def test_an_outcome_has_one_of_the_four_kinds(self):
        def change(stage):
            stage["parts"][0]["gate"]["outcomes"]["advance"]["kind"] = "merge"
        self.assertEqual(self.problems(change), [
            "parts[1].gate.outcomes.advance.kind: 'merge' is not one of ['advance', 'return', 'call', 'stuck']"])

    def test_an_outcome_may_have_any_local_name_but_must_say_its_kind(self):
        def change(stage):
            stage["parts"][0]["gate"]["outcomes"]["pinned"] = {"to": "shape"}
        self.assertEqual(self.problems(change), ["parts[1].gate.outcomes.pinned: missing key kind"])

    def test_an_effect_is_one_of_the_closed_list(self):
        def change(stage):
            stage["parts"][0]["gate"]["outcomes"]["advance"]["effects"].append({"deploy": "production"})
        self.assertEqual(self.problems(change), ["parts[1].gate.outcomes.advance.effects[3]: unknown key deploy"])

    def test_an_advance_may_go_to_several_parts(self):
        def change(stage):
            stage["parts"][0]["gate"]["outcomes"]["advance"]["to"] = ["design/security", "design/architecture"]
        self.assertEqual(self.problems(change), [])

    def test_a_part_may_start_on_the_advance_of_several_parts(self):
        def change(stage):
            stage["parts"][0]["starts-on"] = {"advance-from": ["design/security", "design/architecture"]}
        self.assertEqual(self.problems(change), [])

    def test_an_actor_may_run_a_number_of_times_with_a_variant_for_each_run(self):
        def change(stage):
            stage["parts"][0]["actors"][0].update({"times": "policy.review.reviewers", "variants": ["codex", "claude"]})
        self.assertEqual(self.problems(change), [])

    def test_a_variant_is_a_vendor(self):
        def change(stage):
            stage["parts"][0]["actors"][0]["variants"] = ["claude", "gemini"]
        self.assertEqual(self.problems(change), ["parts[1].actors[1].variants[2]: 'gemini' is not one of ['claude', 'codex']"])

    def test_a_part_starts_on_an_advance_an_event_or_a_signal(self):
        def change(stage):
            stage["parts"][0]["starts-on"] = {"cron": "daily"}
        self.assertEqual(self.problems(change), ["parts[1].starts-on: unknown key cron"])


class LoadModel(unittest.TestCase):
    """The model is a folder: line.yaml, facts.yaml, rules.yaml and one file for each stage."""

    def copy_of_the_model(self):
        line = os.path.join(tempfile.mkdtemp(), "line")
        os.makedirs(line)
        shutil.copy(os.path.join(LINE, "policy.json"), line)
        shutil.copy(os.path.join(LINE, "people.json"), line)
        folder = os.path.join(line, "model")
        shutil.copytree(MODEL, folder)
        return folder

    def rewrite(self, folder, name, old, new):
        path = os.path.join(folder, name)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertIn(old, text)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text.replace(old, new, 1))

    def test_this_repositorys_model_loads_with_no_problem(self):
        model, problems = model_load.load_model(MODEL)
        self.assertEqual(problems, [])
        self.assertEqual(sorted(model), ["bindings", "facts", "item", "line", "people", "policy", "rules", "stages"])
        self.assertEqual(model["people"]["requesters"], ["premanandc"])
        self.assertEqual(sorted(model["item"]["signals"]), ["admit", "answered", "ready"])
        self.assertEqual(model["bindings"]["github"]["parts"]["understand/main"]["workflow"], "line-understand.yml")
        self.assertEqual(model["policy"]["understand"]["max-rounds"], 3)
        self.assertEqual(sorted(model["stages"]), ["intake", "shape", "understand"])
        self.assertEqual(model["stages"]["understand"]["stage"], "understand")

    def test_a_folder_with_no_line_file_is_a_problem(self):
        folder = self.copy_of_the_model()
        os.remove(os.path.join(folder, "line.yaml"))
        self.assertEqual(model_load.load_model(folder), (None, ["line.yaml: no such file"]))

    def test_a_stage_file_is_held_to_the_stage_schema_and_named_with_its_folder(self):
        folder = self.copy_of_the_model()
        self.rewrite(folder, "stages/understand.yaml", "kind: job", "kind: robot")
        self.assertEqual(model_load.load_model(folder), (None, [
            "stages/understand.yaml: parts[1].actors[2].kind: 'robot' is not one of ['person', 'assistant', 'agent', 'job']"]))

    def test_a_stage_file_is_named_after_the_stage_it_holds(self):
        folder = self.copy_of_the_model()
        os.rename(os.path.join(folder, "stages", "understand.yaml"), os.path.join(folder, "stages", "shape.yaml"))
        self.assertEqual(model_load.load_model(folder), (None, [
            "stages/shape.yaml: the file is named shape and holds the stage understand"]))

    def test_a_problem_in_one_file_does_not_hide_a_problem_in_another(self):
        folder = self.copy_of_the_model()
        self.rewrite(folder, "line.yaml", "source-branch:", "branch:")
        self.rewrite(folder, "stages/understand.yaml", "kind: job", "kind: robot")
        _, problems = model_load.load_model(folder)
        self.assertEqual(sorted(p.split(":")[0] for p in problems), ["line.yaml", "line.yaml", "stages/understand.yaml"])

    def test_the_policy_beside_the_model_folder_is_part_of_the_model(self):
        folder = self.copy_of_the_model()
        os.remove(os.path.join(os.path.dirname(folder), "policy.json"))
        self.assertEqual(model_load.load_model(folder), (None, ["policy.json: no such file"]))

    def test_the_people_beside_the_model_folder_are_part_of_the_model(self):
        folder = self.copy_of_the_model()
        os.remove(os.path.join(os.path.dirname(folder), "people.json"))
        self.assertEqual(model_load.load_model(folder), (None, ["people.json: no such file"]))

    def test_a_model_has_an_item_file(self):
        folder = self.copy_of_the_model()
        os.remove(os.path.join(folder, "item.yaml"))
        self.assertEqual(model_load.load_model(folder), (None, ["item.yaml: no such file"]))

    def test_a_policy_that_is_not_json_is_a_problem(self):
        folder = self.copy_of_the_model()
        with open(os.path.join(os.path.dirname(folder), "policy.json"), "w", encoding="utf-8") as f:
            f.write("{not json")
        _, problems = model_load.load_model(folder)
        self.assertEqual(len(problems), 1)
        self.assertRegex(problems[0], r"^policy.json: not JSON: ")

    def test_a_binding_is_held_to_its_schema_and_named_with_its_folder(self):
        folder = self.copy_of_the_model()
        self.rewrite(folder, "bindings/github.yaml", "runs: none", "runs: wild")
        self.assertEqual(model_load.load_model(folder), (None, [
            "bindings/github.yaml: vendors.claude.runs: 'wild' is not one of ['none', 'sandbox']"]))

    def test_a_model_with_no_binding_has_none(self):
        folder = self.copy_of_the_model()
        shutil.rmtree(os.path.join(folder, "bindings"))
        model, problems = model_load.load_model(folder)
        self.assertEqual((model["bindings"], problems), ({}, []))

    def test_a_model_with_no_schema_for_a_file_is_a_problem(self):
        folder = self.copy_of_the_model()
        os.remove(os.path.join(folder, "schema", "stage.schema.json"))
        self.assertEqual(model_load.load_model(folder), (None, ["schema/stage.schema.json: no such file"]))

    def test_a_model_with_no_stages_folder_has_no_stage(self):
        folder = self.copy_of_the_model()
        shutil.rmtree(os.path.join(folder, "stages"))
        model, problems = model_load.load_model(folder)
        self.assertEqual((model["stages"], problems), ({}, []))

    def test_a_file_in_the_stages_folder_that_is_not_yaml_is_a_problem(self):
        folder = self.copy_of_the_model()
        with open(os.path.join(folder, "stages", "notes.txt"), "w", encoding="utf-8") as f:
            f.write("a stray file")
        self.assertEqual(model_load.load_model(folder), (None, ["stages/notes.txt: not a stage file; a stage is <name>.yaml"]))


if __name__ == "__main__":
    unittest.main()
