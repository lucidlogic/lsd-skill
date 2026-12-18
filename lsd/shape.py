"""Dataclasses as JSON: a closed JSON Schema for a class, and a strict reader that builds one from parsed JSON."""
from __future__ import annotations

import dataclasses
import typing
from typing import Any, TypeVar

T = TypeVar("T")
_SCALARS = {str: ("string", str), int: ("integer", int), bool: ("boolean", bool)}


def json_schema(cls: type) -> dict:
    if cls in _SCALARS:
        return {"type": _SCALARS[cls][0]}
    if typing.get_origin(cls) is list:
        return {"type": "array", "items": json_schema(typing.get_args(cls)[0])}
    hints = typing.get_type_hints(cls)
    names = [f.name for f in dataclasses.fields(cls)]
    return {
        "type": "object",
        "properties": {n: json_schema(hints[n]) for n in names},
        "required": names,
        "additionalProperties": False,
    }


def from_json(cls: type[T], data: object) -> T:
    return _build(cls, data, "")


def _build(cls: Any, data: object, path: str) -> Any:
    def fail(msg: str) -> ValueError:
        return ValueError(f"{path}: {msg}" if path else msg)

    got = type(data).__name__
    if cls in _SCALARS:
        name, py = _SCALARS[cls]
        if type(data) is not py:  # exact type: bool is an int subclass, and must not pass as one
            raise fail(f"expected {name}, got {got}")
        return data
    if typing.get_origin(cls) is list:
        if not isinstance(data, list):
            raise fail(f"expected array, got {got}")
        sep = f"{path}[" if path else "["
        return [_build(typing.get_args(cls)[0], x, f"{sep}{i}]") for i, x in enumerate(data)]
    if not isinstance(data, dict):
        raise fail(f"expected object, got {got}")
    fields = {f.name: f for f in dataclasses.fields(cls)}
    hints = typing.get_type_hints(cls)
    dot = f"{path}." if path else ""
    for key in data:
        if key not in fields:
            raise ValueError(f"{dot}{key}: unknown field")
    kwargs = {}
    for name, f in fields.items():
        if name in data:
            kwargs[name] = _build(hints[name], data[name], f"{dot}{name}")
        elif f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING:
            raise ValueError(f"{dot}{name}: missing")
    return cls(**kwargs)
