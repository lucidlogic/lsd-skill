from __future__ import annotations

import asyncio
import json
from dataclasses import replace

from lsd.brief import NONE
from lsd.method_c import run_c
from lsd.outcome import Outcome
from tests.fakes import BRIEF, scripted_c_llm


def gen(tmp_path, r, kind):
    return json.loads((tmp_path / f"gen_{r}_{kind}.json").read_text(encoding="utf-8"))


def assignment(out, r, slot):
    return next(a for a in out.operator_assignments if a["round"] == r and a["slot"] == slot)


def test_c_runs_four_rounds(cfg, tmp_path):
    out = Outcome(); llm = scripted_c_llm(cfg)
    asyncio.run(run_c(BRIEF, cfg, llm, out, tmp_path))
    roles = [r.role for r in llm.records]
    assert roles.count("baseline") == 1 and roles.count("mutate") == 24 and roles.count("judge") == 4
    assert len(out.candidate_ids) == 48 and 1 <= len(out.finalists) <= 3
    for r in range(1, 5):
        for kind in ["mutations", "scores", "steering"]:
            assert (tmp_path / f"gen_{r}_{kind}.json").exists()
    assert (tmp_path / "final.md").exists() and len(out.early_stop_signals) == 4


def test_c_judges_survivors_with_new(cfg, tmp_path):
    # c1-00-0 survives round 1 and carries one soft hit: -1 on F at strictness 2, -2 at strictness 3
    out = Outcome(); llm = scripted_c_llm(cfg, U={"c1-00-0": 10}, soft={"c1-00-0": 1})
    asyncio.run(run_c(BRIEF, cfg, llm, out, tmp_path))
    judges = [rec for rec in llm.records if rec.role == "judge"]
    assert [j.meta["n_candidates"] for j in judges] == [12, 18, 18, 18]
    for r in range(2, 5):
        ids = judges[r - 1].meta["ids"]
        carried = gen(tmp_path, r - 1, "scores")["survivor_ids"]
        assert sorted(ids) == sorted([i for i in out.candidate_ids if i.startswith(f"c{r}-")] + carried)
        assert len(carried) == 6 and judges[r - 1].meta["n_candidates"] == len(ids)
        prompt = llm.prompts["judge"][r - 1].user
        assert all(i in prompt for i in ids) and "the obvious idea" in prompt
        before = {c["id"]: c for c in gen(tmp_path, r - 1, "scores")["assessed"]}
        now = {c["id"]: c for c in gen(tmp_path, r, "scores")["assessed"]}
        for i in carried:  # re-judged, keeping identity
            assert {k: now[i][k] for k in ("operator", "lineage", "round")} == {
                k: before[i][k] for k in ("operator", "lineage", "round")
            }
    assert gen(tmp_path, 1, "scores")["strictness"] == 2 and gen(tmp_path, 2, "scores")["strictness"] == 3
    f_adj = [{c["id"]: c for c in gen(tmp_path, r, "scores")["assessed"]}["c1-00-0"]["f_adj"] for r in (1, 2)]
    assert f_adj == [7, 6]


def test_c_combine_falls_back_to_inversion_in_round_1(cfg, tmp_path):
    out = Outcome(); llm = scripted_c_llm(cfg)
    asyncio.run(run_c(BRIEF, cfg, llm, out, tmp_path))
    assert assignment(out, 1, 4) == {"round": 1, "slot": 4, "assigned": "combine", "operator": "inversion", "parents": []}
    assert "Operator: inversion" in llm.prompts["mutate"][4].user
    scored = {c["id"]: c for c in gen(tmp_path, 1, "scores")["assessed"]}
    assert scored["c1-04-0"]["operator"] == "inversion" and scored["c1-04-0"]["lineage"] == "c1-04-0"


def test_c_combine_breeds_top_two_survivors_in_different_niches(cfg, tmp_path):
    # Round 3 slot 0 is combine. Round 2's top two share a niche, so the second parent is the third best.
    U = {"c2-00-0": 10, "c2-00-1": 9, "c2-01-0": 8}
    out = Outcome(); llm = scripted_c_llm(cfg, U=U, niche={"c2-00-0": "shared", "c2-00-1": "shared"})
    asyncio.run(run_c(BRIEF, cfg, llm, out, tmp_path))
    parents = ["c2-00-0", "c2-01-0"]
    assert assignment(out, 3, 0) == {"round": 3, "slot": 0, "assigned": "combine", "operator": "combine", "parents": parents}
    assert "c2-00-0, c2-01-0" in llm.prompts["mutate"][12].user
    slot0 = gen(tmp_path, 3, "mutations")[0]
    assert [c["parent_ids"] for c in slot0["candidates"]] == [parents, parents]
    scored = {c["id"]: c for c in gen(tmp_path, 3, "scores")["assessed"]}
    assert scored["c3-00-0"]["lineage"] == "c2-00-0" and scored["c3-00-1"]["operator"] == "combine"


def test_c_barren_counts_effective_operator(cfg, tmp_path):
    # With 7 slots the fresh-operator quota is 3, so which operators count as barren changes the rotation.
    cfg7 = replace(cfg, mutation_slots=7)
    winners = ["c1-01-0", "c1-01-1", "c1-02-0", "c1-02-1", "c1-04-0", "c1-04-1"]
    out = Outcome(); llm = scripted_c_llm(cfg7, U={i: 9 for i in winners})
    asyncio.run(run_c(BRIEF, cfg7, llm, out, tmp_path))
    assert gen(tmp_path, 1, "scores")["survivor_ids"] == winners
    # Survivors ran as transplant, scaling and inversion (the combine fallback), so combine is still barren.
    assigned = [a["assigned"] for a in out.operator_assignments if a["round"] == 2]
    assert assigned == ["worst_first", "constraint", "combine", "inversion", "transplant", "scaling", "absurd"]


def test_c_mutate_prompts_carry_survivors_and_steering(cfg, tmp_path):
    out = Outcome(); llm = scripted_c_llm(cfg)
    asyncio.run(run_c(BRIEF, cfg, llm, out, tmp_path))
    first = llm.prompts["mutate"][0].user
    assert first.count(NONE) == 3 and "{{" not in first  # survivors, parents, steering
    second = llm.prompts["mutate"][6].user
    assert all(i in second for i in gen(tmp_path, 1, "scores")["survivor_ids"]) and "keep going" in second
    assert gen(tmp_path, 1, "steering")["steering"] == ["keep going"]


def test_c_finalists_drawn_from_all_round4_scored(cfg, tmp_path):
    # The six U=10 round-4 candidates take every survivor slot but fail the finalist gate.
    top = ["c4-00-0", "c4-00-1", "c4-01-0", "c4-01-1", "c4-02-0", "c4-02-1"]
    U = {i: 10 for i in top} | {"c4-05-1": 9}
    out = Outcome(); llm = scripted_c_llm(cfg, U=U, fail_gate=set(top))
    asyncio.run(run_c(BRIEF, cfg, llm, out, tmp_path))
    survivors = gen(tmp_path, 4, "scores")["survivor_ids"]
    assert sorted(survivors) == top
    assert len(out.finalists) == 3 and out.finalists[0].id == "c4-05-1"
    assert not {f.id for f in out.finalists} & set(survivors)
    assert out.shortlisted_ids == [f.id for f in out.finalists]
    best = out.finalists[0]
    assert best.text == f"{best.title} explained\nSmallest test: {best.title} test"  # the shape A's finalists take
    assert f"[{best.id}] {best.title}: {best.text}" in llm.prompts["judge"][3].user  # what the judge was shown
    final = (tmp_path / "final.md").read_text(encoding="utf-8")
    assert "c4-05-1" in final and best.title in final and "fitness 8.40" in final
