#!/usr/bin/env python3
"""model_load: read one file of the line's model. No model, no key, no network.

A model file is YAML, so that it can carry comments: the reasons a reviewer needs.
It holds only what JSON can hold, written one way, so that every reader sees the
same data and a diff shows the whole of a change:

  - no anchor, no alias and no merge key: nothing is composed out of sight;
  - no key twice in one map: PyYAML would keep the last and say nothing;
  - every key is text: YAML reads `on` as true and `1` as a number;
  - every value is text, a number, true or false, a map or a list: an unquoted
    2026-12-19 is a date in YAML, and JSON has none;
  - a number is written in plain digits: YAML reads 010 as 8 and 1:30 as 90;
  - one document.

A file that reads is then held to a schema, by a small reading of JSON Schema: type
(object, array, string, integer, number, boolean, or a list of these when a value
may be one of several), required, properties, enum, items and additionalProperties
as the one schema for every other key of a map. A key no
schema names is a problem. A schema type this check does not read is a problem too.

  read_yaml(text)                    -> (data or None, problems)
  schema_problems(value, schema, at) -> problems
  load_file(path, schema=None)       -> (data or None, problems), each problem
                                        starting with the file's name
  load_model(folder)                 -> (the whole model or None, problems)

This is the one script of the line that needs PyYAML.
"""
import json
import math
import os
import re

import yaml

TAG = "tag:yaml.org,2002:"
JSON_TAGS = {TAG + t for t in ("str", "int", "float", "bool", "null")}
JSON_NUMBER = re.compile(r"-?(0|[1-9]\d*)(\.\d+)?([eE][-+]?\d+)?")  # YAML also reads 010, 0x1F, 1:30 and 1_000
PYTHON = {"object": dict, "array": list, "string": str, "boolean": bool, "integer": int, "number": (int, float)}
WORDS = {"object": "a map", "array": "a list", "string": "text", "boolean": "true or false",
         "integer": "a whole number", "number": "a number"}
READS_AS = {"bool": "true or false", "int": "a number", "float": "a number", "null": "nothing",
            "timestamp": "a date"}


def reads_as(tag):
    """What YAML took a plain scalar for, in words."""
    name = tag[len(TAG):] if tag.startswith(TAG) else tag.lstrip("!")
    return READS_AS.get(name, name)


def stream_problems(text):
    """Anchors, aliases and a second document: what only the stream of events shows."""
    out, documents = [], 0
    for event in yaml.parse(text, Loader=yaml.SafeLoader):
        line = event.start_mark.line + 1
        if isinstance(event, yaml.DocumentStartEvent):
            documents += 1
            if documents == 2:
                out.append(f"line {line}: a second document starts here; a model file holds one")
        elif isinstance(event, yaml.AliasEvent):
            out.append(f"line {line}: an alias (*{event.anchor}) is not allowed")
        elif getattr(event, "anchor", None):
            out.append(f"line {line}: an anchor (&{event.anchor}) is not allowed")
    return out


def node_problems(node):
    """Merge keys, keys twice, keys that are not text, values JSON cannot hold."""
    out = []
    if isinstance(node, yaml.MappingNode):
        seen = {}
        for key, value in node.value:
            line = key.start_mark.line + 1
            if key.tag == TAG + "merge":
                out.append(f"line {line}: a merge key (<<) is not allowed")
            elif not isinstance(key, yaml.ScalarNode):
                out.append(f"line {line}: a key is text, and this one is a map or a list")
            elif key.tag != TAG + "str":
                out.append(f"line {line}: the key {key.value!r} reads as {reads_as(key.tag)}, and a key is text; quote it")
            elif key.value in seen:
                out.append(f"line {line}: the key {key.value!r} is already on line {seen[key.value]}")
            else:
                seen[key.value] = line
            out += node_problems(value)
    elif isinstance(node, yaml.SequenceNode):
        for value in node.value:
            out += node_problems(value)
    else:
        line = node.start_mark.line + 1
        if node.tag not in JSON_TAGS:
            out.append(f"line {line}: the value {node.value!r} reads as {reads_as(node.tag)}, which JSON cannot hold; quote it")
        elif node.tag == TAG + "float" and not math.isfinite(yaml.SafeLoader("").construct_yaml_float(node)):
            out.append(f"line {line}: the value {node.value!r} is a number JSON cannot hold")
        elif node.tag in (TAG + "int", TAG + "float") and not JSON_NUMBER.fullmatch(node.value):
            out.append(f"line {line}: the value {node.value!r} reads as a number, written as JSON does not write one; "
                       "write it in plain digits, or quote it")
    return out


def read_yaml(text):
    """The data of one model file, or None and every reason it was refused."""
    try:
        problems = stream_problems(text)
        if problems:
            return None, problems
        root = yaml.compose(text, Loader=yaml.SafeLoader)
        if root is None:
            return None, ["the file holds no data"]
        problems = node_problems(root)
        if problems:
            return None, problems
        return yaml.safe_load(text), []
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        where = f"line {mark.line + 1}: " if mark else ""
        return None, [f"{where}not YAML: {getattr(e, 'problem', None) or e}"]


def schema_problems(value, schema, at):
    """Where the value departs from the schema. See the top of this file for what is read.

    <at> names the value in each problem. For the top of a file it is "": a problem
    there is told without a name, and a value below it by its path from the top."""
    kind, it = schema.get("type"), at or "the file"
    if isinstance(kind, list):
        for one in kind:
            if isinstance(value, PYTHON.get(one, ())) and not (isinstance(value, bool) and one != "boolean"):
                return schema_problems(value, {**schema, "type": one}, at)
        return [f"{it} is not " + " or ".join(WORDS.get(k, k) for k in kind)]
    if kind == "object":
        if not isinstance(value, dict):
            return [f"{it} is not a map"]
        named, others = schema.get("properties", {}), schema.get("additionalProperties")
        here = f"{at}: " if at else ""
        out = [f"{here}missing key {k}" for k in schema.get("required", []) if k not in value]
        for k, v in value.items():
            below = f"{at}.{k}" if at else k
            if k in named:
                out += schema_problems(v, named[k], below)
            elif isinstance(others, dict):
                out += schema_problems(v, others, below)
            else:
                out.append(f"{here}unknown key {k}")
        return out
    if kind == "array":
        if not isinstance(value, list):
            return [f"{it} is not a list"]
        return [p for i, v in enumerate(value) for p in schema_problems(v, schema.get("items", {}), f"{it}[{i + 1}]")]
    if kind == "string":
        if not isinstance(value, str):
            return [f"{it} is not text"]
        if not value.strip():
            return [f"{it} is empty"]
        if "enum" in schema and value not in schema["enum"]:
            return [f"{it}: {value!r} is not one of {schema['enum']}"]
        return []
    if kind == "boolean":
        return [] if isinstance(value, bool) else [f"{it} is not true or false"]
    if kind == "integer":
        return [] if isinstance(value, int) and not isinstance(value, bool) else [f"{it} is not a whole number"]
    if kind == "number":
        return [] if isinstance(value, (int, float)) and not isinstance(value, bool) else [f"{it} is not a number"]
    return [f"{it}: the schema names no type this check reads"]


def load_file(path, schema=None, name=None):
    """Read a model file and hold it to its schema. Every problem starts with the file's name."""
    name = name or os.path.basename(path)
    if not os.path.isfile(path):
        return None, [f"{name}: no such file"]
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except UnicodeDecodeError:
        return None, [f"{name}: not UTF-8 text"]
    data, problems = read_yaml(text)
    if not problems and schema is not None:
        problems = schema_problems(data, schema, "")
    if problems:
        return None, [f"{name}: {p}" for p in problems]
    return data, []


def load_schema(schema_dir, name):
    """The schema of one kind of model file, or None and the reason."""
    label = f"schema/{name}.schema.json"
    path = os.path.join(schema_dir, f"{name}.schema.json")
    if not os.path.isfile(path):
        return None, [f"{label}: no such file"]
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f), []
    except ValueError as e:
        return None, [f"{label}: not JSON: {e}"]


def load_model(folder, schema_dir=None, line_dir=None):
    """The whole model, or None and every problem in every file.

    The model is {"line": …, "facts": …, "rules": …, "item": …, "stages": {name: …},
    "bindings": {name: …}, "policy": …, "people": …}: line.yaml, facts.yaml, rules.yaml,
    item.yaml, each stages/<name>.yaml and each bindings/<name>.yaml of <folder>, every
    one held to its schema in <schema_dir>, which is <folder>/schema unless given; and
    policy.json and people.json of <line_dir>, the folder that holds <folder> unless
    given. Those two are the line's own files, and the model refers to them."""
    schema_dir = schema_dir or os.path.join(folder, "schema")
    model, problems = {"stages": {}}, []

    def read(kind, path, name):
        schema, found = load_schema(schema_dir, kind)
        if found:
            if found[0] not in problems:
                problems.extend(found)
            return None
        data, found = load_file(path, schema, name)
        problems.extend(found)
        return data

    for kind in ("line", "facts", "rules", "item"):
        model[kind] = read(kind, os.path.join(folder, kind + ".yaml"), kind + ".yaml")
    for name in ("policy", "people"):
        path = os.path.join(line_dir or os.path.dirname(os.path.abspath(folder)), name + ".json")
        if not os.path.isfile(path):
            problems.append(f"{name}.json: no such file")
            continue
        try:
            with open(path, encoding="utf-8") as f:
                model[name] = json.load(f)
        except ValueError as e:
            problems.append(f"{name}.json: not JSON: {e}")
    stages = os.path.join(folder, "stages")
    for entry in sorted(os.listdir(stages)) if os.path.isdir(stages) else []:
        name, stem = f"stages/{entry}", entry.rsplit(".", 1)[0]
        if not entry.endswith(".yaml"):
            problems.append(f"{name}: not a stage file; a stage is <name>.yaml")
            continue
        stage = read("stage", os.path.join(stages, entry), name)
        if stage is None:
            continue
        if stage["stage"] != stem:
            problems.append(f"{name}: the file is named {stem} and holds the stage {stage['stage']}")
        model["stages"][stage["stage"]] = stage
    model["bindings"] = {}
    bindings = os.path.join(folder, "bindings")
    for entry in sorted(os.listdir(bindings)) if os.path.isdir(bindings) else []:
        if entry.endswith(".yaml"):
            binding = read("binding", os.path.join(bindings, entry), f"bindings/{entry}")
            if binding is not None:
                model["bindings"][entry[:-len(".yaml")]] = binding
    return (None, problems) if problems else (model, [])
