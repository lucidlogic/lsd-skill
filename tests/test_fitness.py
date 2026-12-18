from __future__ import annotations

import pytest

from lsd.fitness import assess, early_stop_signals, pick_finalists, select_survivors, Scored

W = {"U": 0.4, "F": 0.3, "G": 0.3}


def mk(id, U, F, G, niche="n", lineage=None, operator="inversion", round=1,
       hard=False, soft=0, ma=None):
    return Scored(
        id=id, operator=operator, lineage=lineage or id, round=round,
        U=U, F=F, G=G, niche=niche, hard_hit=hard, soft_hits=soft,
        must_achieve=[True] if ma is None else ma,
    )


def pool_niche_x():
    xs = [assess(mk(f"x{i}", 9, 9, 9, niche="x"), 3, W) for i in range(4)]
    others = [assess(mk(f"o{i}", 5, 6, 6, niche=f"o{i}"), 3, W) for i in range(3)]
    return xs + others


def pool_lineage_L():
    ls = [assess(mk(f"l{i}", 9, 9, 9, niche=f"n{i}", lineage="L"), 3, W) for i in range(5)]
    others = [assess(mk(f"o{i}", 5, 6, 6, niche=f"o{i}"), 3, W) for i in range(3)]
    return ls + others


def three_niches():
    return [mk(f"s{i}", 5, 5, 5, niche=f"n{i}") for i in range(3)]


def two_niches():
    return [mk(f"s{i}", 5, 5, 5, niche=f"n{i % 2}") for i in range(3)]


def test_intent_weighting_example():
    a, b = assess(mk("a", 10, 3, 9), 4, W), assess(mk("b", 5, 9, 9), 4, W)
    assert a.killed is None and a.fitness == pytest.approx(7.6)
    assert b.fitness == pytest.approx(7.4)


def test_kills():
    assert assess(mk("a", 8, 5, 9, soft=1), 4, W).killed == "intent_floor"   # F 5-3=2 < 3
    assert assess(mk("a", 8, 5, 9, soft=1), 2, W).f_adj == 4                  # no intent floor at 2
    assert assess(mk("a", 8, 8, 4), 4, W).killed == "quality_floor"
    assert assess(mk("a", 8, 8, 4), 3, W).killed is None
    assert assess(mk("a", 8, 8, 9, hard=True), 1, W).killed == "hard_exclusion"
    assert assess(mk("a", 8, 5, 9, soft=2), 1, W).f_adj == 5                  # level 1 ignores soft


def test_assess_returns_new_instance_and_floors_f_adj_at_zero():
    c = mk("a", 8, 1, 9, soft=3)
    out = assess(c, 3, W)
    assert out is not c and c.fitness == 0 and c.killed is None
    assert out.f_adj == 0


def test_kill_order_hard_before_quality():
    assert assess(mk("a", 8, 8, 1, hard=True), 4, W).killed == "hard_exclusion"


def test_niche_cap(cfg):
    assert sum(s.niche == "x" for s in select_survivors(pool_niche_x(), cfg)) == 2


def test_lineage_cap(cfg):
    assert sum(s.lineage == "L" for s in select_survivors(pool_lineage_L(), cfg)) == 3


def test_wildcard_and_size(cfg):
    pool = [assess(mk(f"h{i}", 6, 8, 8, niche=f"n{i}"), 2, W) for i in range(6)]
    wild = assess(mk("w", 10, 1, 5, niche="odd"), 2, W)
    out = select_survivors(pool + [wild], cfg)
    assert len(out) == 6 and wild in out and out[0].id == "h0"  # elite first


def test_killed_never_survive(cfg):
    alive = [assess(mk(f"a{i}", 6, 8, 8, niche=f"n{i}"), 3, W) for i in range(3)]
    dead = [assess(mk(f"d{i}", 9, 9, 1, niche=f"m{i}"), 3, W) for i in range(2)]
    assert all(d.killed for d in dead)
    out = select_survivors(alive + dead, cfg)
    assert sorted(s.id for s in out) == ["a0", "a1", "a2"]


def test_finalist_gate():
    top = assess(mk("t", 10, 9, 9, ma=[True, False]), 4, W)
    a = assess(mk("a", 7, 8, 8, niche="n1"), 4, W)
    a2 = assess(mk("a2", 7, 7, 8, niche="n1"), 4, W)
    b = assess(mk("b", 6, 8, 8, niche="n2"), 4, W)
    assert [f.id for f in pick_finalists([top, a, a2, b], 3)] == ["a", "b"]


def test_finalist_excludes_hard_hit_and_killed():
    hard = assess(mk("h", 10, 9, 9, hard=True), 4, W)
    low = assess(mk("l", 10, 9, 2, niche="m"), 4, W)
    ok = assess(mk("ok", 5, 7, 7, niche="k"), 4, W)
    assert [f.id for f in pick_finalists([hard, low, ok], 3)] == ["ok"]


def test_early_stop():
    assert "plateau" in early_stop_signals([(3, 6.0), (3, 6.1), (3, 6.2)], three_niches())
    assert early_stop_signals([(2, 5.0), (3, 6.0), (3, 6.1), (4, 6.0)], three_niches()) == []
    assert early_stop_signals([(2, 5.0)], two_niches()) == ["diversity_collapse"]
