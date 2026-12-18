"""Test doubles for the LLM wrapper, plus shared test constants.

garden-club.json is an invented test brief: Hollyhock Lane Community Garden and everything in it are fictional.
"""
from __future__ import annotations

import itertools
import json
from pathlib import Path
from typing import Callable

from openai.types.responses import Response
from pydantic import BaseModel

from lsd.brief import load_brief
from lsd.config import load_config
from lsd.llm import CallFailed, CallRecord, Usage, cost_usd
from lsd.prompts import Rendered
from lsd.schemas import BaselineOut, JudgeOut, MutateOut, NewCandidate, ScoreOut

FIX = Path(__file__).parent / "fixtures"
BRIEF_PATH = FIX / "garden-club.json"
BRIEF = load_brief(BRIEF_PATH)
R = Rendered("sys", "user", "h")
MODEL = load_config().model  # what a reply reports by default


def reply(obj, refusal=None, status="completed", reason=None, inp=1000, cached=0, cache_write=0, out=500,
          model=MODEL, usage=True) -> Response:
    """A Responses API response: a reasoning item, then a message holding `obj` (as JSON unless already a string)
    or, if `refusal` is given, a refusal item.

    `inp` counts cached and cache-written tokens and `out` counts reasoning tokens, as the API reports them.
    """
    text = obj if isinstance(obj, str) else json.dumps(obj)
    content = ([{"type": "refusal", "refusal": refusal}] if refusal is not None
               else [{"type": "output_text", "text": text, "annotations": []}])
    return Response.model_validate({
        "id": "resp_1", "object": "response", "created_at": 0, "model": model, "status": status,
        "incomplete_details": {"reason": reason} if reason else None,
        "parallel_tool_calls": True, "tool_choice": "auto", "tools": [],
        "output": [
            {"type": "reasoning", "id": "rs_1", "summary": []},
            {"type": "message", "id": "msg_1", "role": "assistant", "status": status, "content": content},
        ],
        "usage": {
            "input_tokens": inp, "input_tokens_details": {"cached_tokens": cached, "cache_write_tokens": cache_write},
            "output_tokens": out, "output_tokens_details": {"reasoning_tokens": out // 2},
            "total_tokens": inp + out,
        } if usage else None,
    })


class FakeClient:
    """Stands in for AsyncOpenAI: `responses.create(**kwargs)` records the request and returns the next reply."""

    def __init__(self, replies: list):
        self.replies = list(replies)
        self.calls: list[dict] = []
        self.responses = self

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.replies.pop(0)


class FakeLLM:
    """Same surface as LLM; replies come from per-role handlers, costs from per-role floats or callables.

    With a log_path, each call is appended there as JSONL, as LLM does.
    """

    def __init__(self, cfg, handlers: dict[str, Callable[[Rendered, dict], BaseModel]], cost: dict[str, float | Callable[[dict], float]],
                 log_path: Path | None = None):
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
            role=role, prompt_hash=prompt.hash, model=self.cfg.model, usage=Usage(), cost_usd=c,
            elapsed_s=0.0, stop_reason="completed", attempt=1, ok=not error, error=error, meta=meta,
        )
        self.records.append(rec)
        if self.log_path:
            with Path(self.log_path).open("a") as f:
                f.write(rec.model_dump_json() + "\n")
        if error:
            raise CallFailed(f"{role}: {error}")
        return result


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
