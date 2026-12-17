import asyncio
import shutil

import pytest
import yaml
from pydantic import ValidationError

from lsd.brief import Brief
from lsd.ideate import ideate
from tests.fakes import BRIEF, BRIEF_PATH, fake_factory, fake_llm


def stopping_factory(cfg):
    """Every judge reply is unusable, so C ends incomplete."""
    def unusable(p, m):
        raise ValueError("refusal")

    def make(log_path):
        llm = fake_llm(cfg, log_path)
        llm.handlers["judge"] = unusable
        return llm
    return make


def rejudged(cfg, **fields):
    """C's fakes, with `fields` set on every judge score."""
    def make(log_path):
        llm = fake_llm(cfg, log_path)
        judge = llm.handlers["judge"]
        llm.handlers["judge"] = lambda p, m: (v := judge(p, m)).model_copy(
            update={"scores": [s.model_copy(update=fields) for s in v.scores]})
        return llm
    return make


def raising_factory(cfg, role, error):
    """C's fakes, except that each `role` call raises `error`, as an API error or Ctrl-C would."""
    def make(log_path):
        llm = fake_llm(cfg, log_path)
        call = llm.call

        async def raise_on(r, *args, **kwargs):
            if r == role:
                raise error
            return await call(r, *args, **kwargs)

        llm.call = raise_on
        return llm
    return make


def put_brief(root):
    """The garden-club fixture, where the skill writes briefs."""
    path = root / "ideas" / "garden-club" / "brief.yaml"
    path.parent.mkdir(parents=True)
    shutil.copy(BRIEF_PATH, path)
    return path


def test_brief_takes_a_lowercase_name_up_to_48_characters():
    data = yaml.safe_load(BRIEF_PATH.read_text())
    for good in ("garden-club-2", "a" * 48):
        assert Brief(**data | {"id": good}).id == good
    for bad in ("Garden-Club", "Has Space", "-leading", "", "a" * 49):
        with pytest.raises(ValidationError):
            Brief(**data | {"id": bad})


def test_ideate_runs_c_into_ideas(cfg, tmp_path, capsys):
    path = put_brief(tmp_path)
    final = asyncio.run(ideate(path, tmp_path, cfg, fake_factory(cfg)))
    assert final == tmp_path / "ideas" / "garden-club" / "1" / "final.md"
    assert final.read_text().startswith("# Method C finalists: garden-club")
    assert (final.parent / "calls.jsonl").is_file()
    assert (final.parent / "brief.yaml").read_text() == path.read_text()  # each run keeps the brief it ran on
    out = capsys.readouterr().out
    n = final.read_text().count("\n## ")
    assert n == 3 and f"garden-club: {n} ideas in" in out and "final.md" in out and "$" in out


def test_ideate_counts_the_ideas_that_reached_final_md(cfg, tmp_path, capsys):
    """One shared niche leaves one finalist, not cfg.finalists."""
    final = asyncio.run(ideate(put_brief(tmp_path), tmp_path, cfg, rejudged(cfg, niche="same")))
    assert final.read_text().count("\n## ") == 1 and "garden-club: 1 ideas in" in capsys.readouterr().out


def test_ideate_numbers_each_run(cfg, tmp_path):
    path = put_brief(tmp_path)
    asyncio.run(ideate(path, tmp_path, cfg, fake_factory(cfg)))
    final = asyncio.run(ideate(path, tmp_path, cfg, fake_factory(cfg)))
    assert final.parent.name == "2"


def test_ideate_reports_a_run_that_stopped_early(cfg, tmp_path, capsys):
    path = put_brief(tmp_path)
    final = asyncio.run(ideate(path, tmp_path, cfg, stopping_factory(cfg)))
    assert final is None
    out = capsys.readouterr().out
    assert "garden-club: stopped early" in out and "spent $" in out


def test_ideate_reports_a_run_where_no_candidate_passed_the_gate(cfg, tmp_path, capsys):
    gate = [False] * len(BRIEF.must_achieve)
    assert asyncio.run(ideate(put_brief(tmp_path), tmp_path, cfg, rejudged(cfg, must_achieve=gate))) is None
    out = capsys.readouterr().out
    assert "garden-club: no candidate passed the finalist gate; spent $" in out
    assert f"logs in {tmp_path / 'ideas' / 'garden-club' / '1'}" in out


@pytest.mark.parametrize("role, error, spent, reason", [
    ("mutate", RuntimeError("connection reset"), "0.05", "failed (RuntimeError: connection reset)"),  # baseline billed
    ("baseline", KeyboardInterrupt(), "0.00", "interrupted"),
    ("baseline", asyncio.CancelledError(), "0.00", "interrupted"),  # how a real Ctrl-C reaches run_c under asyncio.run
])
def test_ideate_prints_the_spend_and_folder_before_reraising(cfg, tmp_path, capsys, role, error, spent, reason):
    with pytest.raises(type(error)):
        asyncio.run(ideate(put_brief(tmp_path), tmp_path, cfg, raising_factory(cfg, role, error)))
    out = capsys.readouterr().out
    assert f"garden-club: {reason}; spent ${spent}; logs in {tmp_path / 'ideas' / 'garden-club' / '1'}" in out
