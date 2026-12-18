from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from lsd import cli
from lsd.brief import Brief
from lsd.cli import main
from lsd.ideate import ideate
from lsd.shape import from_json
from tests.fakes import BRIEF, BRIEF_PATH, fake_factory, fake_llm

ROOT = Path(__file__).resolve().parent.parent
FULL_RUN = "29 calls, 0 tokens, about $1.65 at API prices; on a Claude plan this counts against your usage"  # baseline, 24 mutates, 4 judges at the fake's costs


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
        llm.handlers["judge"] = lambda p, m: replace(v := judge(p, m), scores=[replace(s, **fields) for s in v.scores])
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
    path = root / "ideas" / "garden-club" / "brief.json"
    path.parent.mkdir(parents=True)
    shutil.copy(BRIEF_PATH, path)
    return path


def test_brief_takes_a_lowercase_name_up_to_48_characters():
    data = json.loads(BRIEF_PATH.read_text(encoding="utf-8"))
    for good in ("garden-club-2", "a" * 48):
        assert from_json(Brief, data | {"id": good}).id == good
    for bad in ("Garden-Club", "Has Space", "-leading", "", "a" * 49):
        with pytest.raises(ValueError, match="id: must be a lowercase name"):
            from_json(Brief, data | {"id": bad})


def test_ideate_runs_c_into_ideas(cfg, tmp_path, capsys):
    path = put_brief(tmp_path)
    final = asyncio.run(ideate(path, tmp_path, cfg, fake_factory(cfg)))
    assert final == tmp_path / "ideas" / "garden-club" / "1" / "final.md"
    assert final.read_text(encoding="utf-8").startswith("# Method C finalists: garden-club")
    assert (final.parent / "calls.jsonl").is_file()
    assert (final.parent / "brief.json").read_bytes() == path.read_bytes()  # each run keeps the brief it ran on
    assert final.read_text(encoding="utf-8").count("\n## ") == 3
    assert capsys.readouterr().out == f"garden-club: 3 ideas in {final} (0 min, {FULL_RUN})\n"


def test_ideate_counts_the_ideas_that_reached_final_md(cfg, tmp_path, capsys):
    """One shared niche leaves one finalist, not cfg.finalists."""
    final = asyncio.run(ideate(put_brief(tmp_path), tmp_path, cfg, rejudged(cfg, niche="same")))
    assert final.read_text(encoding="utf-8").count("\n## ") == 1
    assert capsys.readouterr().out == f"garden-club: 1 ideas in {final} (0 min, {FULL_RUN})\n"


def test_ideate_numbers_each_run(cfg, tmp_path):
    path = put_brief(tmp_path)
    asyncio.run(ideate(path, tmp_path, cfg, fake_factory(cfg)))
    final = asyncio.run(ideate(path, tmp_path, cfg, fake_factory(cfg)))
    assert final.parent.name == "2"


def test_ideate_reports_a_run_that_stopped_early(cfg, tmp_path, capsys):
    path = put_brief(tmp_path)
    final = asyncio.run(ideate(path, tmp_path, cfg, stopping_factory(cfg)))
    assert final is None
    assert capsys.readouterr().out == (  # baseline, 6 mutates and the judge
        "garden-club: stopped early (judge: ValueError: refusal); used 0 min, 8 calls, 0 tokens, about $0.45 at API prices; on a Claude plan this counts against your usage;"
        f" logs in {tmp_path / 'ideas' / 'garden-club' / '1'}\n")


def test_ideate_reports_a_run_where_no_candidate_passed_the_gate(cfg, tmp_path, capsys):
    gate = [False] * len(BRIEF.must_achieve)
    assert asyncio.run(ideate(put_brief(tmp_path), tmp_path, cfg, rejudged(cfg, must_achieve=gate))) is None
    assert capsys.readouterr().out == (f"garden-club: no candidate passed the finalist gate; used 0 min, {FULL_RUN};"
                                       f" logs in {tmp_path / 'ideas' / 'garden-club' / '1'}\n")


@pytest.mark.parametrize("role, error, used, reason", [
    ("mutate", RuntimeError("connection reset"), "0 min, 1 calls, 0 tokens, about $0.05",  # the baseline was used
     "failed (RuntimeError: connection reset)"),
    ("baseline", KeyboardInterrupt(), "0 min, 0 calls, 0 tokens, about $0.00", "interrupted"),
    # how a real Ctrl-C reaches run_c under asyncio.run
    ("baseline", asyncio.CancelledError(), "0 min, 0 calls, 0 tokens, about $0.00", "interrupted"),
])
def test_ideate_prints_the_usage_and_folder_before_reraising(cfg, tmp_path, capsys, role, error, used, reason):
    with pytest.raises(type(error)):
        asyncio.run(ideate(put_brief(tmp_path), tmp_path, cfg, raising_factory(cfg, role, error)))
    out = capsys.readouterr().out
    folder = tmp_path / "ideas" / "garden-club" / "1"
    assert out == f"garden-club: {reason}; used {used} at API prices; on a Claude plan this counts against your usage; logs in {folder}\n"


def cli_env(tmp_path, monkeypatch, factory=None):
    """chdir to an empty folder, send runs to tmp_path/home, and swap Claude Code for fakes."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LSD_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(cli, "claude_llms",
                        lambda cfg, claude, env, model: factory(cfg) if factory else fake_factory(cfg))


def test_runs_from_a_folder_without_templates(tmp_path, monkeypatch):
    cli_env(tmp_path, monkeypatch)
    assert main(["ideate", str(BRIEF_PATH)]) == 0
    assert (tmp_path / "home" / "ideas" / "garden-club" / "1" / "final.md").is_file()


def test_creates_a_missing_home(tmp_path, monkeypatch):
    cli_env(tmp_path, monkeypatch)
    monkeypatch.setenv("LSD_HOME", str(tmp_path / "new" / "deeper"))
    assert main(["ideate", str(BRIEF_PATH)]) == 0
    assert (tmp_path / "new" / "deeper").is_dir()


def test_refuses_an_unwritable_home(tmp_path, monkeypatch, capsys):
    calls = []
    cli_env(tmp_path, monkeypatch)
    monkeypatch.setattr(cli, "claude_llms", lambda cfg, claude, env, model: calls.append(1))
    ro = tmp_path / "ro"
    ro.mkdir(mode=0o500)
    monkeypatch.setenv("LSD_HOME", str(ro))
    try:
        with pytest.raises(SystemExit) as e:
            main(["ideate", str(BRIEF_PATH)])
    finally:
        ro.chmod(0o700)
    assert e.value.code == 2 and str(ro) in capsys.readouterr().err and calls == []


def test_version(capsys):
    with pytest.raises(SystemExit) as e:
        main(["--version"])
    assert e.value.code == 0 and capsys.readouterr().out.strip() == "lsd-ideas 0.2.0"


def test_ideate_command_exits_1_when_c_stops_early(tmp_path, monkeypatch):
    cli_env(tmp_path, monkeypatch, lambda cfg: stopping_factory(cfg))
    assert main(["ideate", str(BRIEF_PATH)]) == 1


def test_ideate_command_exits_1_when_no_candidate_passes_the_gate(tmp_path, monkeypatch, capsys):
    gate = [False] * len(BRIEF.must_achieve)
    cli_env(tmp_path, monkeypatch, lambda cfg: rejudged(cfg, must_achieve=gate))
    assert main(["ideate", str(BRIEF_PATH)]) == 1
    assert capsys.readouterr().out.split("\n", 2)[2] == (f"garden-club: no candidate passed the finalist gate; used 0 min, {FULL_RUN};"
                                       f" logs in {tmp_path / 'home' / 'ideas' / 'garden-club' / '1'}\n")


@pytest.mark.parametrize("text, why", [
    ('{"id": ', "Expecting"),  # bad JSON
    ("", "empty"),
    ("[" * 30000, "nested too deeply"),
    ("[]", "expected object"),
    (None, "No such file"),
])
def test_ideate_command_refuses_a_brief_it_cannot_read(tmp_path, monkeypatch, capsys, text, why):
    cli_env(tmp_path, monkeypatch)
    path = tmp_path / "brief.json"
    if text is not None:
        path.write_text(text, encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        main(["ideate", str(path)])
    err = capsys.readouterr().err
    assert e.value.code == 2 and why in err and str(path) in err
    assert not (tmp_path / "home" / "ideas" / "garden-club").exists()


def edited_brief(tmp_path, **changes):
    data = json.loads(BRIEF_PATH.read_text(encoding="utf-8")) | changes
    path = tmp_path / "brief.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_refuses_an_uppercase_id(tmp_path, monkeypatch, capsys):
    cli_env(tmp_path, monkeypatch)
    with pytest.raises(SystemExit) as e:
        main(["ideate", str(edited_brief(tmp_path, id="Garden-Club"))])
    err = capsys.readouterr().err
    assert e.value.code == 2 and "lowercase" in err and "brief.json" in err


def test_ideate_command_names_the_bad_field(tmp_path, monkeypatch, capsys):
    """A valid id with a missing field is refused for that field, not for the id."""
    cli_env(tmp_path, monkeypatch)
    path = edited_brief(tmp_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    del data["decision_date"]
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        main(["ideate", str(path)])
    err = capsys.readouterr().err
    assert e.value.code == 2 and "decision_date" in err and "lowercase" not in err


@pytest.mark.parametrize("changes, why", [
    ({"intent": "grow\x00the club"}, "NUL character"),  # it would crash the claude child's launch
    ({"context": "x" * 65536}, "over the 64 KB limit"),
    ({"intent": "\ud800"}, "UTF-8"),  # a lone surrogate would crash the child's launch  # the brief travels in one command-line argument
])
def test_ideate_command_refuses_a_brief_the_claude_command_line_cannot_carry(tmp_path, monkeypatch, capsys, changes, why):
    cli_env(tmp_path, monkeypatch)
    with pytest.raises(SystemExit) as e:
        main(["ideate", str(edited_brief(tmp_path, **changes))])
    err = capsys.readouterr().err
    assert e.value.code == 2 and "brief.json: can't use it as a brief: " in err and why in err


def test_sigterm_takes_the_interrupted_path(tmp_path):
    """A stopped background task sends SIGTERM; the run must still print its usage and folder, and exit 130-style."""
    script = (
        "import asyncio, sys\n"
        "from lsd import cli\n"
        "from tests.fakes import fake_llm\n"
        "def factory(cfg, claude, env, model):\n"
        "    def make(log_path):\n"
        "        llm = fake_llm(cfg, log_path)\n"
        "        async def block(*a, **k):\n"
        "            print('ready', flush=True)\n"
        "            await asyncio.sleep(60)\n"
        "        llm.call = block\n"
        "        return llm\n"
        "    return make\n"
        "cli.claude_llms = factory\n"
        f"cli.main(['ideate', {str(BRIEF_PATH)!r}])\n"
    )
    env = {**os.environ, "LSD_HOME": str(tmp_path / "home")}  # the fake claude is first on its PATH
    p = subprocess.Popen([sys.executable, "-c", script], env=env, cwd=ROOT, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, encoding="utf-8")
    assert [p.stdout.readline().strip() for _ in range(3)][-1] == "ready"  # after the two check lines
    p.send_signal(signal.SIGTERM)
    out, err = p.communicate(timeout=30)
    assert "garden-club: interrupted; used 0 min, 0 calls, 0 tokens, about $0.00 at API prices; on a Claude plan this counts against your usage; logs in " in out
    assert "KeyboardInterrupt" in err and p.returncode == -signal.SIGINT  # killed by SIGINT: a shell reports 130


NOT_SIGNED_IN = "Claude Code is not signed in: run /login, then try again\n"


def test_check_on_a_plan(monkeypatch, capsys):
    monkeypatch.setenv("LSD_MODEL", "claude-x")
    assert main(["check"]) == 0
    assert capsys.readouterr().out == "billing: plan (pro)\nmodel: claude-x\n"


def test_check_with_an_api_key(fake_claude, capsys):
    fake_claude.set(auth='{"loggedIn": true, "authMethod": "api_key"}')
    assert main(["check"]) == 0
    assert capsys.readouterr().out == "billing: per-token (api_key)\nmodel: Claude Code's default\n"


def test_check_refuses_when_signed_out(fake_claude, capsys):
    fake_claude.set(auth='{"loggedIn": false}')
    with pytest.raises(SystemExit) as e:
        main(["check"])
    assert e.value.code == 2
    assert capsys.readouterr().err == NOT_SIGNED_IN


def test_check_refuses_without_claude(monkeypatch, capsys):
    monkeypatch.setenv("PATH", "/nonexistent")
    with pytest.raises(SystemExit) as e:
        main(["check"])
    assert e.value.code == 2
    assert capsys.readouterr().err == "can't find the claude command on PATH; lsd runs its loop through Claude Code\n"


def test_ideate_refuses_before_any_call_when_signed_out(tmp_path, monkeypatch, fake_claude, capsys):
    cli_env(tmp_path, monkeypatch)
    fake_claude.set(auth='{"loggedIn": false}')
    with pytest.raises(SystemExit) as e:
        main(["ideate", str(BRIEF_PATH)])
    assert e.value.code == 2
    assert capsys.readouterr().err == NOT_SIGNED_IN
    assert fake_claude.calls() == []
    assert not (tmp_path / "home" / "ideas" / "garden-club").exists()
