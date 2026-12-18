"""Method C: a baseline call, then rounds of mutate, judge and select; finalists from the last round."""
from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from lsd.brief import NONE, Brief
from lsd.config import Config
from lsd.fitness import Scored, early_stop_signals, pick_finalists, select_survivors, top3_avg
from lsd.operators import c_slots
from lsd.pool import DESCRIPTIONS, bullets, gather_all, judge_pool, listing, mutate_call
from lsd.prompts import render
from lsd.outcome import Finalist, Outcome, idea_text
from lsd.schemas import BaselineOut

FALLBACK = "inversion"  # what a combine slot runs as when there aren't two survivors to breed
IDENTITY = ("id", "operator", "lineage", "round", "title", "text")  # the Scored fields that don't come from the judge


def _identity(c: Scored) -> dict:
    return {k: getattr(c, k) for k in IDENTITY}


def _combine_parents(survivors: list[Scored]) -> list[str]:
    """The two highest-fitness survivors in different niches, or [] if there aren't two."""
    ranked = sorted(survivors, key=lambda c: (-c.fitness, c.id))
    for second in ranked[1:]:
        if second.niche != ranked[0].niche:
            return [ranked[0].id, second.id]
    return []


def _write(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _final_md(brief_id: str, finalists: list[Scored], pool_size: int) -> str:
    lines = [
        f"# Method C finalists: {brief_id}",
        "",
        f"Ranked by fitness from the {pool_size} candidates scored in the last round.",
        "",
    ]
    if not finalists:
        lines.append("No candidate passed the finalist gate.")
    for rank, c in enumerate(finalists, 1):
        lines += [
            f"## {rank}. {c.title} ({c.id})",
            "",
            f"U {c.U}, F {c.F} (after penalties {c.f_adj}), G {c.G}, fitness {c.fitness:.2f}, niche: {c.niche}",
            "",
            c.text,
            "",
        ]
    return "\n".join(lines)


async def run_c(brief: Brief, cfg: Config, llm, out: Outcome, log_dir: Path) -> None:
    log_dir = Path(log_dir)
    brief_vars = brief.prompt_vars()
    baseline = await llm.call("baseline", render("baseline", brief_vars), BaselineOut)
    _write(log_dir / "baseline.json", asdict(baseline))

    survivors: list[Scored] = []
    steering: list[str] = []
    barren: set[str] = set()
    cursor = 0
    history: list[tuple[int, float]] = []
    assessed: list[Scored] = []
    n = cfg.candidates_per_slot
    for r in range(1, cfg.rounds + 1):
        strictness = cfg.strictness_schedule[r - 1]
        ops, cursor = c_slots(cursor, barren, cfg.mutation_slots, cfg.fresh_operator_share)
        slots = []
        for i, assigned in enumerate(ops):
            parents = _combine_parents(survivors) if assigned == "combine" else []
            op = FALLBACK if assigned == "combine" and not parents else assigned
            slots.append({"round": r, "slot": i, "assigned": assigned, "operator": op, "parents": parents})
        out.operator_assignments.extend(slots)

        # Mutate: one call per slot, run together.
        by_id = {s.id: s for s in survivors}
        survivors_text, steering_text = listing([_identity(s) for s in survivors]), bullets(steering)
        results = await gather_all([
            mutate_call(llm, brief_vars, n, slot, survivors_text, steering_text, set(by_id)) for slot in slots
        ])

        new: list[dict] = []
        mutations = []
        for slot, res in zip(slots, results):
            logged = []
            for k, cand in enumerate(res.candidates):
                if slot["operator"] == "combine":
                    cand.parent_ids = list(slot["parents"])
                cid = f"c{r}-{slot['slot']:02d}-{k}"
                out.candidate_ids.append(cid)
                lineage = by_id[cand.parent_ids[0]].lineage if cand.parent_ids else cid
                new.append({"id": cid, "operator": slot["operator"], "lineage": lineage, "round": r,
                            "title": cand.title, "text": idea_text(cand.description, cand.first_test)})
                logged.append({"id": cid, **asdict(cand)})
            mutations.append({**slot, "candidates": logged})
        _write(log_dir / f"gen_{r}_mutations.json", mutations)

        # Judge new candidates and carried survivors together, then select in code.
        pool = new + [_identity(s) for s in survivors]
        verdict, assessed = await judge_pool(llm, brief, cfg, pool, strictness, baseline.ideas)
        survivors = select_survivors(assessed, cfg)
        steering = verdict.steering
        barren = set(DESCRIPTIONS) - {c.operator for c in survivors if c.round == r}

        history.append((strictness, top3_avg(assessed)))
        out.early_stop_signals.append({"round": r, "signals": early_stop_signals(history, survivors)})
        _write(log_dir / f"gen_{r}_scores.json", {
            "round": r,
            "strictness": strictness,
            "judge": asdict(verdict),
            "assessed": [asdict(c) for c in assessed],
            "survivor_ids": [c.id for c in survivors],
        })
        _write(log_dir / f"gen_{r}_steering.json", {"round": r, "steering": steering})

    finalists = pick_finalists(assessed, cfg.finalists)
    out.shortlisted_ids = [c.id for c in finalists]
    out.finalists = [Finalist(id=c.id, title=c.title, text=c.text) for c in finalists]
    (log_dir / "final.md").write_text(_final_md(brief.id, finalists, len(assessed)), encoding="utf-8")
