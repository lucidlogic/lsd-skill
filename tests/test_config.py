from __future__ import annotations

from dataclasses import asdict

from lsd.fitness import RULES
from lsd.llm import ATTEMPTS, DEADLINE_S


def test_config_values(cfg):
    assert asdict(cfg) == {
        "effort": "high",
        "weights": {"U": 0.4, "F": 0.3, "G": 0.3},
        "strictness_schedule": (2, 3, 3, 4),
        "rounds": 4,
        "mutation_slots": 6,
        "candidates_per_slot": 2,
        "survivors": 6,
        "niche_cap": 2,
        "lineage_cap": 3,
        "wildcard_slots": 1,
        "fresh_operator_share": 0.4,
        "finalists": 3,
        "concurrency": 6,
    }
    assert (ATTEMPTS, DEADLINE_S) == (2, 1800)


def test_schedule_has_one_known_level_per_round(cfg):
    assert len(cfg.strictness_schedule) == cfg.rounds
    assert all(level in RULES for level in cfg.strictness_schedule)
