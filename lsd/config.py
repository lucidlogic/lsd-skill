"""The loop's settings: fixed values, not a config file."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Config:
    effort: str = "high"
    weights: dict[str, float] = field(default_factory=lambda: {"U": 0.4, "F": 0.3, "G": 0.3})
    strictness_schedule: tuple[int, ...] = (2, 3, 3, 4)  # one level per round, each a key of fitness.RULES
    rounds: int = 4
    mutation_slots: int = 6
    candidates_per_slot: int = 2
    survivors: int = 6
    niche_cap: int = 2
    lineage_cap: int = 3
    wildcard_slots: int = 1
    fresh_operator_share: float = 0.4
    finalists: int = 3
    concurrency: int = 6
