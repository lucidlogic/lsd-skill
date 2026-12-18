"""What a run produces: its candidates, finalists, operator assignments and early-stop signals."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Finalist:
    id: str
    title: str
    text: str


def idea_text(how_it_works: str, smallest_test: str) -> str:
    """One shape for every method's idea text, so the card writer reformats a test it was given."""
    return f"{how_it_works}\nSmallest test: {smallest_test}"


@dataclass
class Outcome:
    candidate_ids: list = field(default_factory=list)
    shortlisted_ids: list = field(default_factory=list)
    finalists: list = field(default_factory=list)
    operator_assignments: list = field(default_factory=list)
    early_stop_signals: list = field(default_factory=list)
    allowance_usd: float | None = None
    allowance_source: str | None = None
