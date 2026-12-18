"""Fitness, kill rules, survivor and finalist selection."""

from __future__ import annotations

from dataclasses import dataclass, replace

from lsd.config import Config


@dataclass(frozen=True)
class Rule:
    floor_g: int
    soft_penalty: int
    intent_floor: int | None
    behaviour: str


# Values from the spec section 8 strictness table; behaviour is its "Judging behaviour" cell.
RULES: dict[int, Rule] = {
    1: Rule(2, 0, None, 'Keep anything with a spark. Reward uniqueness heavily. Kill only incoherence'),
    2: Rule(3, 1, None, "Tolerate half-baked ideas if they're interesting"),
    3: Rule(4, 2, None, "Reward weird-but-good; penalise the obvious; kill what can't work"),
    4: Rule(5, 3, 3, 'Require a clear, specific idea with a plausible path to working; generic ideas killed'),
    5: Rule(6, 4, 3, 'Only ideas that are both surprising and credibly good as this kind of work survive'),
}


@dataclass
class Scored:
    id: str
    operator: str
    lineage: str
    round: int
    U: int
    F: int
    G: int
    niche: str
    hard_hit: bool
    soft_hits: int
    must_achieve: list[bool]
    title: str = ""
    text: str = ""
    f_adj: float = 0
    fitness: float = 0
    killed: str | None = None


def assess(c: Scored, strictness: int, weights: dict[str, float]) -> Scored:
    rule = RULES[strictness]
    f_adj = max(0, c.F - rule.soft_penalty * c.soft_hits)
    killed = None
    if c.hard_hit:
        killed = "hard_exclusion"
    elif c.G < rule.floor_g:
        killed = "quality_floor"
    elif rule.intent_floor is not None and f_adj < rule.intent_floor:
        killed = "intent_floor"
    fitness = weights["U"] * c.U + weights["F"] * f_adj + weights["G"] * c.G
    return replace(c, f_adj=f_adj, fitness=fitness, killed=killed)


def select_survivors(pool: list[Scored], cfg: Config) -> list[Scored]:
    alive = sorted((c for c in pool if not c.killed), key=lambda c: (-c.fitness, c.id))
    out: list[Scored] = []

    def fits(c: Scored) -> bool:
        return (
            sum(o.niche == c.niche for o in out) < cfg.niche_cap
            and sum(o.lineage == c.lineage for o in out) < cfg.lineage_cap
        )

    for c in alive:  # elite first, then fill
        if len(out) >= cfg.survivors - cfg.wildcard_slots:
            break
        if not out or fits(c):
            out.append(c)
    for c in sorted(alive, key=lambda c: (-c.U, c.id)):  # wildcard: highest U left
        if len(out) >= cfg.survivors:
            break
        if c not in out and fits(c):
            out.append(c)
            break
    for c in alive:  # top up if no wildcard qualified
        if len(out) >= cfg.survivors:
            break
        if c not in out and fits(c):
            out.append(c)
    return out


def pick_finalists(pool: list[Scored], n: int) -> list[Scored]:
    gated = [c for c in pool if not c.killed and all(c.must_achieve) and not c.hard_hit]
    out: list[Scored] = []
    for c in sorted(gated, key=lambda c: (-c.fitness, c.id)):
        if len(out) >= n:
            break
        if all(o.niche != c.niche for o in out):
            out.append(c)
    return out


def top3_avg(pool: list[Scored]) -> float:
    top = sorted((c.fitness for c in pool if not c.killed), reverse=True)[:3]
    return sum(top) / len(top) if top else 0.0


def early_stop_signals(history: list[tuple[int, float]], survivors: list[Scored]) -> list[str]:
    signals = []
    if len(history) >= 3:
        last = history[-3:]
        same_level = last[0][0] == last[1][0] == last[2][0]
        small = all(b[1] - a[1] < 0.3 for a, b in zip(last, last[1:]))
        if same_level and small:
            signals.append("plateau")
    if len({s.niche for s in survivors}) < 3:
        signals.append("diversity_collapse")
    return signals
