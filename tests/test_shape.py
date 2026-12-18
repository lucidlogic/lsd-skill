from __future__ import annotations

from dataclasses import dataclass

import pytest

from lsd.shape import from_json, json_schema


@dataclass
class Inner:
    n: int
    ok: bool


@dataclass
class Outer:
    name: str
    tags: list[str]
    inner: list[Inner]
    note: str = ""


GOOD = {"name": "x", "tags": ["a"], "inner": [{"n": 1, "ok": True}]}


def test_json_schema_is_closed_and_fully_required():
    assert json_schema(Outer) == {
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "tags": {"type": "array", "items": {"type": "string"}},
            "inner": {"type": "array", "items": {
                "type": "object",
                "properties": {"n": {"type": "integer"}, "ok": {"type": "boolean"}},
                "required": ["n", "ok"],
                "additionalProperties": False,
            }},
            "note": {"type": "string"},
        },
        "required": ["name", "tags", "inner", "note"],
        "additionalProperties": False,
    }


def test_from_json_builds_nested_and_fills_defaults():
    assert from_json(Outer, GOOD) == Outer("x", ["a"], [Inner(1, True)], "")


@pytest.mark.parametrize("data, message", [
    ({k: v for k, v in GOOD.items() if k != "name"}, "name: missing"),
    (GOOD | {"extra": 1}, "extra: unknown field"),
    (GOOD | {"tags": "x"}, "tags: expected array, got str"),
    (GOOD | {"inner": [{"n": True, "ok": True}]}, "inner[0].n: expected integer, got bool"),
    (GOOD | {"inner": [{"n": 1, "ok": 1}]}, "inner[0].ok: expected boolean, got int"),
    ("str", "expected object, got str"),
])
def test_from_json_refuses(data, message):
    with pytest.raises(ValueError) as e:
        from_json(Outer, data)
    assert str(e.value) == message
