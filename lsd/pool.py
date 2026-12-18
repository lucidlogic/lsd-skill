"""The mutate and judge calls each round makes."""

from __future__ import annotations

import asyncio
from functools import partial

from lsd.brief import NONE, Brief
from lsd.config import Config
from lsd.fitness import RULES, Scored, assess
from lsd.operators import OPERATORS
from lsd.prompts import render
from lsd.schemas import JudgeOut, MutateOut, ScoreOut, validate_judge, validate_mutate

DESCRIPTIONS = dict(OPERATORS)


def bullets(items: list[str]) -> str:
    return "\n".join(f"- {i}" for i in items) or NONE


def listing(cands: list[dict]) -> str:
    """One entry per candidate, led by its ID so the judge and mutator can refer to it."""
    return "\n".join(f"[{c['id']}] {c['title']}: {c['text']}" for c in cands) or NONE


def scored(c: dict, s: ScoreOut) -> Scored:
    return Scored(
        **c, U=s.U, F=s.F, G=s.G, niche=s.niche, hard_hit=s.hard_hit,
        soft_hits=len(s.soft_hits), must_achieve=s.must_achieve,
    )


async def gather_all(calls: list) -> list:
    """Let every call finish (and so be metered) before a failed one ends the run."""
    results = await asyncio.gather(*calls, return_exceptions=True)
    failed = next((e for e in results if isinstance(e, BaseException)), None)
    if failed is not None:
        raise failed
    return results


def mutate_call(llm, brief_vars: dict, n: int, slot: dict, survivors: str, steering: str, allowed_parents: set[str]):
    """The coroutine for one mutation slot."""
    prompt = render("mutate", {
        **brief_vars,
        "n": str(n),
        "survivors": survivors,
        "steering": steering,
        "operator": slot["operator"],
        "operator_description": DESCRIPTIONS[slot["operator"]],
        "parents": ", ".join(slot["parents"]) or NONE,
    })
    return llm.call("mutate", prompt, MutateOut, validate=partial(validate_mutate, n=n, allowed_parents=allowed_parents))


async def judge_pool(
    llm, brief: Brief, cfg: Config, pool: list[dict], strictness: int, baseline_ideas: list[str]
) -> tuple[JudgeOut, list[Scored]]:
    """One judge call over the pool, then fitness assessed in code."""
    ids = [c["id"] for c in pool]
    prompt = render("judge", {
        **brief.prompt_vars(),
        "strictness": str(strictness),
        "strictness_rules": RULES[strictness].behaviour,
        "baseline": bullets(baseline_ideas),
        "candidates": listing(pool),
    })
    verdict = await llm.call(
        "judge", prompt, JudgeOut,
        validate=partial(validate_judge, pool_ids=ids, n_criteria=len(brief.must_achieve)),
        meta={"n_candidates": len(pool), "ids": ids},
    )
    by_id = {s.id: s for s in verdict.scores}
    return verdict, [assess(scored(c, by_id[c["id"]]), strictness, cfg.weights) for c in pool]
