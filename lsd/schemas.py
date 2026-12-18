"""Structured output schemas and response validators."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class BaselineOut:
    ideas: list[str]


@dataclass
class NewCandidate:
    title: str
    description: str
    first_test: str
    parent_ids: list[str]


@dataclass
class MutateOut:
    candidates: list[NewCandidate]


@dataclass
class ScoreOut:
    id: str
    U: int
    F: int
    G: int
    niche: str
    hard_hit: bool
    soft_hits: list[str]
    must_achieve: list[bool]
    reason: str


@dataclass
class JudgeOut:
    criteria: list[str]
    scores: list[ScoreOut]
    steering: list[str]


def validate_judge(out: JudgeOut, pool_ids: list[str], n_criteria: int) -> None:
    """Raise ValueError unless every pool ID is scored exactly once and values are in range."""
    got = [s.id for s in out.scores]
    problems = []
    if sorted(got) != sorted(pool_ids):
        missing = sorted(set(pool_ids) - set(got))
        invented = sorted(set(got) - set(pool_ids))
        dupes = sorted({i for i in got if got.count(i) > 1})
        problems.append(f"ids: missing {missing}, invented {invented}, duplicated {dupes}")
    for s in out.scores:
        if len(s.must_achieve) != n_criteria:
            problems.append(f"{s.id}: {len(s.must_achieve)} must_achieve answers, expected {n_criteria}")
        for dim in ("U", "F", "G"):
            if not 0 <= getattr(s, dim) <= 10:
                problems.append(f"{s.id}: {dim}={getattr(s, dim)} outside 0-10")
    if problems:
        raise ValueError("; ".join(problems))


def validate_mutate(out: MutateOut, n: int, allowed_parents: set[str]) -> None:
    """Raise ValueError unless there are exactly n candidates with parents from the survivors."""
    problems = []
    if len(out.candidates) != n:
        problems.append(f"{len(out.candidates)} candidates, expected {n}")
    for c in out.candidates:
        bad = sorted(set(c.parent_ids) - allowed_parents)
        if bad:
            problems.append(f"{c.title!r}: parent ids not in survivors: {bad}")
    if problems:
        raise ValueError("; ".join(problems))
