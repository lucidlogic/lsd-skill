"""Team brief: loading, validation and prompt variables."""

from datetime import date
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

NONE = "none supplied"


class Tried(BaseModel):
    idea: str
    reason: str


class Brief(BaseModel):
    model_config = ConfigDict(extra="forbid")  # a mistyped key must fail, not drop the owner's constraint

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,47}$")  # lowercase: it names the run's folder
    team: str
    work_type: str
    decision_date: date
    intent: str
    must_achieve: list[str] = Field(min_length=1, max_length=3)
    hard_exclusions: list[str] = []
    soft_avoidances: list[str] = []
    seeds: list[str] = []
    context: str = ""
    front_runner: str = ""
    reference_unique: str = ""
    reference_generic: str = ""
    tried: list[Tried] = []

    def prompt_vars(self) -> dict[str, str]:
        def text(s: str) -> str:
            return s.strip() or NONE

        def bullets(items: list[str]) -> str:
            return "\n".join(f"- {i}" for i in items) or NONE

        return {
            "team": text(self.team),
            "work_type": text(self.work_type),
            "decision_date": self.decision_date.isoformat(),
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
    data = yaml.safe_load(Path(path).read_text())
    if not isinstance(data, dict):
        raise ValueError("it is empty or not a YAML mapping of brief fields")
    return Brief(**data)
