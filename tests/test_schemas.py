from __future__ import annotations

import pytest

from lsd.schemas import (
    BaselineOut,
    JudgeOut,
    MutateOut,
    NewCandidate,
    ScoreOut,
    validate_judge,
    validate_mutate,
)
from lsd.shape import from_json, json_schema


def judge(ids, ma=None, U=5):
    ma = [True] if ma is None else ma
    scores = [
        ScoreOut(id=i, U=U, F=5, G=5, niche="a b", hard_hit=False, soft_hits=[], must_achieve=ma, reason="r")
        for i in ids
    ]
    return JudgeOut(criteria=["c"] * len(ma), scores=scores, steering=[])


def mutate(n, parents=()):
    return MutateOut(
        candidates=[
            NewCandidate(title=f"t{i}", description="d", first_test="ft", parent_ids=list(parents)) for i in range(n)
        ]
    )


def test_validate_judge_ok():
    validate_judge(judge(["c1", "c2"]), ["c1", "c2"], 1)


def test_validate_judge_missing_id():
    with pytest.raises(ValueError):
        validate_judge(judge(["c1"]), ["c1", "c2"], 1)


def test_validate_judge_duplicate_or_invented_id():
    with pytest.raises(ValueError):
        validate_judge(judge(["c1", "c1"]), ["c1"], 1)
    with pytest.raises(ValueError):
        validate_judge(judge(["c1", "zz"]), ["c1"], 1)


def test_validate_judge_criteria_count_and_range():
    with pytest.raises(ValueError):
        validate_judge(judge(["c1"], ma=[True, True]), ["c1"], 1)
    with pytest.raises(ValueError):
        validate_judge(judge(["c1"], U=11), ["c1"], 1)
    with pytest.raises(ValueError):
        validate_judge(judge(["c1"], U=-1), ["c1"], 1)


def test_validate_mutate():
    validate_mutate(mutate(n=2, parents=["c1"]), 2, {"c1"})
    with pytest.raises(ValueError):
        validate_mutate(mutate(n=1), 2, set())
    with pytest.raises(ValueError):
        validate_mutate(mutate(n=2, parents=["x"]), 2, {"c1"})


def test_new_candidate_requires_first_test():
    with pytest.raises(ValueError, match="first_test: missing"):
        from_json(NewCandidate, {"title": "t", "description": "d", "parent_ids": []})


def objects(node):
    """Every object node in a JSON schema, the root included."""
    if node.get("type") == "object":
        yield node
    for child in node.get("properties", {}).values():
        yield from objects(child)
    if "items" in node:
        yield from objects(node["items"])


@pytest.mark.parametrize("cls", [BaselineOut, MutateOut, JudgeOut], ids=lambda c: c.__name__)
def test_call_schemas_are_closed_and_fully_required(cls):
    found = list(objects(json_schema(cls)))
    assert found
    for node in found:
        assert node["additionalProperties"] is False and node["required"] == list(node["properties"])
