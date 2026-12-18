from __future__ import annotations

import dataclasses
import json

import pytest

from lsd.brief import Brief, load_brief
from lsd.prompts import TEMPLATES, render
from lsd.shape import from_json
from tests.fakes import BRIEF_PATH

EXTRA = {
    "baseline": {},
    "mutate": {
        "operator": "Inversion",
        "operator_description": "Reverse a core assumption.",
        "n": "2",
        "survivors": "- c1: title",
        "steering": "none yet",
        "parents": "c1",
    },
    "judge": {
        "strictness": "3",
        "strictness_rules": "Balanced.",
        "baseline": "- obvious idea",
        "candidates": "c1 | title | description",
    },
}
MINIMAL = Brief(id="minimal", team="t", work_type="w", decision_date="2027-01-01", intent="i", must_achieve=["a"])


def test_load_brief_and_vars():
    b = load_brief(BRIEF_PATH)
    assert b.id == "garden-club"
    v = b.prompt_vars()
    assert "Posters" in v["tried"] and "because" in v["tried"]


@pytest.mark.parametrize("text, why", [("", "it is empty"), ("[]", "expected object")])
def test_load_brief_refuses_empty_or_non_object_json(tmp_path, text, why):
    path = tmp_path / "brief.json"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=why):
        load_brief(path)


def test_render_empty_optionals():
    for name in ["baseline", "mutate", "judge"]:
        r = render(name, MINIMAL.prompt_vars() | EXTRA[name])
        assert "{{" not in r.system + r.user
        assert r.system and r.user and len(r.hash) == 12
    assert "none supplied" in render("baseline", MINIMAL.prompt_vars()).system


def test_every_method_prompt_carries_the_whole_brief():
    """Spec §3: every method gets the same brief, examples, existing ideas, constraints and seeds."""
    b = load_brief(BRIEF_PATH)
    marked = {k: f"<<{k}>>" for k in b.prompt_vars()}
    assert set(marked) == {f.name for f in dataclasses.fields(Brief)} - {"id"}  # a new brief field must reach the prompts too
    for name in ["baseline", "mutate", "judge"]:
        r = render(name, marked | EXTRA[name])
        assert [k for k, v in marked.items() if v not in r.system + r.user] == [], name


def test_judge_presents_blocks_plain():
    t = (TEMPLATES / "judge.md").read_text()
    assert "\n{{candidates}}\n" in t and "\n{{baseline}}\n" in t


def test_render_unfilled_raises():
    with pytest.raises(KeyError):
        render("mutate", {})


def test_brief_rejects_bad_id_and_four_criteria():
    base = dict(id="garden-club", team="t", work_type="w", decision_date="2026-12-01", intent="i", must_achieve=["a"])
    Brief(**base)
    with pytest.raises(ValueError, match="id: must be a lowercase name"):
        Brief(**base | {"id": "Garden Club"})
    for outcomes in (["a", "b", "c", "d"], []):
        with pytest.raises(ValueError, match="must_achieve: give 1 to 3 outcomes"):
            Brief(**base | {"must_achieve": outcomes})


@pytest.mark.parametrize("day", ["2027-3-1", "2027-02-30"])
def test_brief_refuses_a_bad_date(day):
    with pytest.raises(ValueError, match="decision_date: must be an ISO date"):
        Brief(id="a", team="t", work_type="w", decision_date=day, intent="i", must_achieve=["a"])


def test_brief_rejects_a_mistyped_key():
    base = dict(id="garden-club", team="t", work_type="w", decision_date="2026-12-01", intent="i", must_achieve=["a"])
    data = json.loads(BRIEF_PATH.read_text(encoding="utf-8")) | {"hard_exclusion": ["no paid ads"]}
    with pytest.raises(ValueError, match="hard_exclusion: unknown field"):
        from_json(Brief, data)


def test_mutate_asks_for_a_first_test():
    mutate = (TEMPLATES / "mutate.md").read_text()
    assert "first_test" in mutate and "the smallest test that would show this works" in mutate


def test_judge_strictness_heading_is_neutral():
    b = load_brief(BRIEF_PATH)
    system = render("judge", b.prompt_vars() | EXTRA["judge"]).system
    assert "Strictness level 3. How strict to be:\nBalanced." in system and "harshly" not in system
