"""Prompt templates: a system part, a `---USER---` line, then a user part."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import NamedTuple

TEMPLATES = Path(__file__).parent / "templates"
SEPARATOR = "\n---USER---\n"
_PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")


class Rendered(NamedTuple):
    system: str
    user: str
    hash: str


def file_hash(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:12]


def _fill(text: str, vars: dict[str, str]) -> str:
    missing = sorted({k for k in _PLACEHOLDER.findall(text) if k not in vars})
    if missing:
        raise KeyError(f"unfilled placeholders: {', '.join(missing)}")
    return _PLACEHOLDER.sub(lambda m: str(vars[m.group(1)]), text)


def render(name: str, vars: dict[str, str], templates_dir: Path = TEMPLATES) -> Rendered:
    path = Path(templates_dir) / f"{name}.md"
    system, sep, user = path.read_text(encoding="utf-8").partition(SEPARATOR)
    if not sep:
        raise ValueError(f"{path} has no ---USER--- line")
    return Rendered(_fill(system, vars).strip(), _fill(user, vars).strip(), file_hash(path))
