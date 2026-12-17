import pytest
from pydantic import BaseModel, ValidationError

from lsd import schemas
from lsd.llm import text_format
from lsd.schemas import (
    JudgeOut,
    MutateOut,
    NewCandidate,
    ScoreOut,
    validate_judge,
    validate_mutate,
)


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
    with pytest.raises(ValidationError, match="first_test"):
        NewCandidate.model_validate({"title": "t", "description": "d", "parent_ids": []})


# Keywords the strict conversion is known to produce for these models. Anything else (a default, a min/max,
# a length or pattern from a pydantic constraint) may be rejected in strict mode: check it there, or move the
# constraint into a validate_* function, as the 0-10 score range already is.
STRICT_KEYWORDS = {"type", "properties", "required", "additionalProperties", "items", "$defs", "$ref", "title",
                   "description", "anyOf", "enum"}
SCHEMAS = [v for v in vars(schemas).values()
           if isinstance(v, type) and issubclass(v, BaseModel) and v.__module__ == schemas.__name__]


def nodes(node):
    """Every subschema in a JSON schema, the root included."""
    yield node
    for key in ("properties", "$defs"):
        for child in node.get(key, {}).values():
            yield from nodes(child)
    if "items" in node:
        yield from nodes(node["items"])
    for child in node.get("anyOf", []):
        yield from nodes(child)


def test_schema_list_covers_every_call_schema():
    assert {schemas.BaselineOut, schemas.MutateOut, schemas.JudgeOut} <= set(SCHEMAS)


@pytest.mark.parametrize("model", SCHEMAS, ids=lambda m: m.__name__)
def test_every_schema_converts_to_strict(model):
    f = text_format(model)
    assert f["type"] == "json_schema" and f["name"] == model.__name__ and f["strict"] is True
    for node in nodes(f["schema"]):
        assert node.keys() <= STRICT_KEYWORDS, f"{model.__name__}: {sorted(node.keys() - STRICT_KEYWORDS)}"
        if "properties" in node:  # strict mode: every object is closed and lists every property as required
            assert node["additionalProperties"] is False and node["required"] == list(node["properties"])
