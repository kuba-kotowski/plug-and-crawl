import json

import pytest
import yaml
from pydantic import ValidationError

from plugandcrawl import Pipeline
from plugandcrawl.plug.template import load_template

TEXT = {"kind": "text"}
CSS = {"css": "x"}


def load(*fields):
    pipeline = Pipeline({"info": {"name": "t"}, "fields": list(fields)})
    return pipeline.template


@pytest.mark.parametrize("name, dump", [("t.yaml", yaml.safe_dump), ("t.yml", yaml.safe_dump), ("t.json", json.dumps)])
def test_template_is_loaded_from_file(tmp_path, name, dump):
    source = {"info": {"name": "t"}, "fields": [{"name": "a", "find": CSS, "read": TEXT}]}
    path = tmp_path / name
    path.write_text(dump(source), encoding="utf-8")
    assert load_template(path) == load_template(str(path)) == load_template(source)


def test_kind_and_by_are_inferred():
    field = load({"name": "a", "find": {"xpath": "//a"}, "read": {"attribute": "href"}}).fields[0]
    assert (field.find.by, field.read.kind) == ("xpath", "attribute")


@pytest.mark.parametrize("field, message", [
    ({"name": "a", "find": CSS}, "read"),
    ({"name": "a", "read": TEXT}, "requires a 'find'"),
    ({"name": "a", "find": {"css": ""}, "read": TEXT}, "requires a 'find'"),
    ({"name": "a", "find": CSS, "read": TEXT, "options": {"multiple": True, "flat": True}}, "nested 'fields'"),
    ({"name": "a", "find": CSS, "read": {"fields": []}, "options": {"flat": True}}, "multiple"),
    ({"name": "a", "find": CSS, "read": TEXT, "options": {"required": True, "default": 1}}, "mutually exclusive"),
    ({"name": "a", "find": {"by": "css", "frame": "iframe"}, "read": TEXT}, "'frame' requires"),
    ({"name": "a", "find": CSS, "read": {"fields": []}, "parse": "int"}, "'parse' is not supported"),
    ({"name": "a", "find": CSS, "read": TEXT, "parse": {"to_str": None, "to_int": None}}, "'parse' step must be"),
    ({"name": "a", "find": CSS, "read": TEXT, "parse": ["to_str", 5]}, "'parse' step must be"),
])
def test_invalid_fields_are_rejected(field, message):
    with pytest.raises(ValidationError, match=message):
        load(field)


def test_nested_and_defined_fields_do_not_need_find():
    load(
        {"name": "const", "read": {"value": 1}},
        {"name": "block", "find": CSS, "read": {"fields": [{"name": "a", "read": TEXT}]}},
    )


def test_wrong_file_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="must be a .json, .yaml or .yml file"):
        load_template(str(tmp_path / "template.txt"))
    with pytest.raises(FileNotFoundError):
        load_template(str(tmp_path / "missing.yaml"))
    with pytest.raises(TypeError, match="got NoneType"):
        load_template(None)
