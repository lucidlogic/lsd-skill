"""Team brief: loading, validation and prompt variables."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from lsd.shape import from_json

NONE = "none supplied"
MAX_BYTES = 64 * 1024  # the fields go to claude in one --system-prompt argument; Linux caps one at 128 KiB


@dataclass
class Tried:
    idea: str
    reason: str


@dataclass
class Brief:  # from_json refuses unknown keys: a mistyped key must fail, not drop the owner's constraint
    id: str  # lowercase: it names the run's folder
    team: str
    work_type: str
    decision_date: str
    intent: str
    must_achieve: list[str]
    hard_exclusions: list[str] = field(default_factory=list)
    soft_avoidances: list[str] = field(default_factory=list)
    seeds: list[str] = field(default_factory=list)
    context: str = ""
    front_runner: str = ""
    reference_unique: str = ""
    reference_generic: str = ""
    tried: list[Tried] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,47}", self.id):
            raise ValueError("id: must be a lowercase name such as garden-club (a-z, 0-9 and -, up to 48 characters)")
        if not 1 <= len(self.must_achieve) <= 3:
            raise ValueError("must_achieve: give 1 to 3 outcomes")
        try:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", self.decision_date):
                raise ValueError
            date.fromisoformat(self.decision_date)
        except ValueError:
            raise ValueError("decision_date: must be an ISO date such as 2027-03-01") from None

    def prompt_vars(self) -> dict[str, str]:
        def text(s: str) -> str:
            return s.strip() or NONE

        def bullets(items: list[str]) -> str:
            return "\n".join(f"- {i}" for i in items) or NONE

        return {
            "team": text(self.team),
            "work_type": text(self.work_type),
            "decision_date": self.decision_date,
            "intent": text(self.intent),
            "must_achieve": bullets(self.must_achieve),
            "hard_exclusions": bullets(self.hard_exclusions),
            "soft_avoidances": bullets(self.soft_avoidances),
            "seeds": bullets(self.seeds),
            "context": text(self.context),
            "front_runner": text(self.front_runner),
            "tried": bullets([f"{t.idea} (set aside because {t.reason})" for t in self.tried]),
            "reference_unique": text(self.reference_unique),
            "reference_generic": text(self.reference_generic),
        }


def load_brief(path: Path) -> Brief:
    text = Path(path).read_text(encoding="utf-8")
    if not text.strip():
        raise ValueError("it is empty")
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise ValueError("it is over the 64 KB limit; shorten its text")
    try:
        brief = from_json(Brief, json.loads(text))
    except RecursionError:
        raise ValueError("its brackets are nested too deeply") from None
    fields = brief.prompt_vars().values()
    if any("\x00" in v for v in fields):
        raise ValueError("a field holds a NUL character (\\u0000)")
    try:
        for v in fields:
            v.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("a field holds a character that is not valid UTF-8 (a lone \\ud800-style escape)") from None
    return brief
