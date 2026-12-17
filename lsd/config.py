"""Run configuration."""

import hashlib
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

DEFAULT_CONFIG = Path(__file__).parent / "config.yaml"
Effort = Literal["minimal", "low", "medium", "high"]


class Pricing(BaseModel):
    """USD per million tokens."""

    model_config = ConfigDict(extra="forbid")

    input: float
    output: float
    cache_read: float
    cache_write: float


class Config(BaseModel):
    """Checked when loaded, so a bad config fails before any spend rather than mid-run in C."""

    model_config = ConfigDict(extra="forbid")  # a mistyped key must fail, not be ignored

    model: str
    effort: Effort
    max_tokens: int
    weights: dict[str, float]
    strictness_schedule: list[int]
    rounds: int
    mutation_slots: int
    candidates_per_slot: int
    survivors: int
    niche_cap: int
    lineage_cap: int
    wildcard_slots: int
    fresh_operator_share: float
    finalists: int
    concurrency: int
    pricing: Pricing
    config_hash: str = ""

    @model_validator(mode="after")
    def _consistent(self) -> "Config":
        from lsd.fitness import RULES  # imported here: fitness imports this module

        if len(self.strictness_schedule) != self.rounds:
            raise ValueError(f"strictness_schedule has {len(self.strictness_schedule)} levels but rounds is "
                             f"{self.rounds}; give one level per round")
        for s in self.strictness_schedule:
            if s not in RULES:
                raise ValueError(f"strictness level {s} is not in the strictness table ({min(RULES)}-{max(RULES)})")
        return self


def file_hash(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:12]


def load_config(path: Path = DEFAULT_CONFIG) -> Config:
    path = Path(path)
    data = yaml.safe_load(path.read_text())
    return Config(**data, config_hash=file_hash(path))
