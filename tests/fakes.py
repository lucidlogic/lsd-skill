"""Test doubles for the LLM wrapper, plus shared test constants.

garden-club.json is an invented test brief: Hollyhock Lane Community Garden and everything in it are fictional.
"""
from __future__ import annotations

import itertools
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable

from lsd.brief import load_brief
from lsd.llm import CallFailed, CallRecord, Usage, summary
from lsd.prompts import Rendered
from lsd.schemas import BaselineOut, JudgeOut, MutateOut, NewCandidate, ScoreOut

FIX = Path(__file__).parent / "fixtures"
BRIEF_PATH = FIX / "garden-club.json"
BRIEF = load_brief(BRIEF_PATH)
R = Rendered("sys", "user", "h")


class FakeLLM:
    """Same surface as LLM; replies come from per-role handlers, costs from per-role floats or callables.

    With a log_path, each call is appended there as JSONL, as LLM does.
    """

    def __init__(self, cfg, handlers: dict[str, Callable[[Rendered, dict], Any]],
                 cost: dict[str, float | Callable[[dict], float]], log_path: Path | None = None):
        self.cfg = cfg
        self.handlers = handlers
        self.costs = cost
        self.log_path = log_path
        self.spent = 0.0
        self.usage = Usage()
        self.retries = 0
        self.records: list[CallRecord] = []

    async def call(self, role, prompt, schema, validate=None, meta=None):
        meta = meta or {}
        handler = self.handlers[role]
        c = self.costs[role]
        c = c(meta) if callable(c) else c
        error, result = "", None
        try:
            result = handler(prompt, meta)
            if validate:
                validate(result)
        except Exception as e:
            error = f"{type(e).__name__}: {e}"
        self.spent += c
        rec = CallRecord(
            role=role, prompt_hash=prompt.hash, model="claude-test-model", usage=Usage(), cost_usd=c,
            elapsed_s=0.0, stop_reason="success", attempt=1, ok=not error, error=error, meta=meta,
        )
        self.records.append(rec)
        if self.log_path:
            with Path(self.log_path).open("a", encoding="utf-8") as f:
                f.write(json.dumps(asdict(rec), ensure_ascii=False) + "\n")
        if error:
            raise CallFailed(f"{role}: {error}")
        return result

    def summary(self) -> str:
        return summary(self.records)


def scripted_c_llm(cfg, U=None, niche=None, soft=None, fail_gate=()):
    """Mutate returns fresh candidates; judge scores every pool ID with U from a table, F=8, G=8, niche=ID."""
    U, niche, soft = U or {}, niche or {}, soft or {}
    counter = itertools.count()
    n_criteria = len(BRIEF.must_achieve)
    prompts = {"mutate": [], "judge": []}

    def mutate(p, m):
        prompts["mutate"].append(p)
        titles = [f"idea {next(counter)}" for _ in range(cfg.candidates_per_slot)]
        return MutateOut(candidates=[
            NewCandidate(title=t, description=f"{t} explained", first_test=f"{t} test", parent_ids=[]) for t in titles
        ])

    def judge(p, m):
        prompts["judge"].append(p)
        scores = [
            ScoreOut(
                id=i, U=U.get(i, 5), F=8, G=8, niche=niche.get(i, i), hard_hit=False,
                soft_hits=["avoided thing"] * soft.get(i, 0),
                must_achieve=[i not in fail_gate] * n_criteria, reason="r",
            )
            for i in m["ids"]
        ]
        return JudgeOut(criteria=list(BRIEF.must_achieve), scores=scores, steering=["keep going"])

    llm = FakeLLM(
        cfg,
        {"baseline": lambda p, m: BaselineOut(ideas=["the obvious idea"]), "mutate": mutate, "judge": judge},
        {"baseline": 0.05, "mutate": 0.05, "judge": 0.10},
    )
    llm.prompts = prompts
    return llm


def fake_llm(cfg, log_path):
    """C's scripted LLM, logging each call to log_path as LLM does."""
    llm = scripted_c_llm(cfg)
    llm.log_path = log_path
    return llm


def fake_factory(cfg):
    return lambda log_path: fake_llm(cfg, log_path)
