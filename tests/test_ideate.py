from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

import httpx2 as httpx
import openai
import pytest

from lsd import cli
from lsd.brief import Brief
from lsd.cli import main
from lsd.ideate import ideate
from lsd.shape import from_json
from tests.fakes import BRIEF, BRIEF_PATH, fake_factory, fake_llm

ROOT = Path(__file__).resolve().parent.parent


def _resp(status):
    return httpx.Response(status, request=httpx.Request("POST", "https://api.openai.com/v1/responses"))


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
    assert final.read_text().startswith("# Method C finalists: garden-club")
    assert (final.parent / "calls.jsonl").is_file()
    assert (final.parent / "brief.json").read_bytes() == path.read_bytes()  # each run keeps the brief it ran on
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


def cli_env(tmp_path, monkeypatch, factory=None):
    """chdir to an empty folder, send runs to tmp_path/home, and swap the API for fakes."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LSD_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setattr(cli, "api_llms", lambda cfg, semaphore: factory(cfg) if factory else fake_factory(cfg))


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
    monkeypatch.setattr(cli, "api_llms", lambda cfg, semaphore: calls.append(1))  # building a client is a call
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
    assert e.value.code == 0 and capsys.readouterr().out.strip() == "lsd-ideas 0.1.0"


def test_ideate_command_exits_1_when_c_stops_early(tmp_path, monkeypatch):
    cli_env(tmp_path, monkeypatch, lambda cfg: stopping_factory(cfg))
    assert main(["ideate", str(BRIEF_PATH)]) == 1


def test_ideate_command_exits_1_when_no_candidate_passes_the_gate(tmp_path, monkeypatch, capsys):
    gate = [False] * len(BRIEF.must_achieve)
    cli_env(tmp_path, monkeypatch, lambda cfg: rejudged(cfg, must_achieve=gate))
    assert main(["ideate", str(BRIEF_PATH)]) == 1
    out = capsys.readouterr().out
    assert "garden-club: no candidate passed the finalist gate; spent $" in out
    assert f"logs in {tmp_path / 'home' / 'ideas' / 'garden-club' / '1'}" in out


@pytest.mark.parametrize("text, why", [
    ('{"id": ', "Expecting"),  # bad JSON
    ("", "empty"),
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


def test_ideate_command_refuses_without_an_api_key(tmp_path, monkeypatch, capsys):
    cli_env(tmp_path, monkeypatch)
    monkeypatch.delenv("OPENAI_API_KEY")
    with pytest.raises(SystemExit) as e:
        main(["ideate", str(BRIEF_PATH)])
    assert e.value.code == 2
    assert capsys.readouterr().err.strip() == "OPENAI_API_KEY is not set: export it before starting Claude Code"
    assert not (tmp_path / "home").exists()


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


@pytest.mark.parametrize("error, line", [
    (openai.AuthenticationError("Incorrect API key provided: sk-abc****wxyz", response=_resp(401), body=None),
     "OpenAI refused the key (401): check OPENAI_API_KEY"),
    (openai.PermissionDeniedError("Project sk-abc****wxyz lacks model access", response=_resp(403), body=None),
     "OpenAI refused the call (403): this key has no access to "),
])
def test_a_rejected_key_prints_one_line_without_the_servers_message(cfg, tmp_path, capsys, error, line):
    with pytest.raises(SystemExit) as e:
        asyncio.run(ideate(put_brief(tmp_path), tmp_path, cfg, raising_factory(cfg, "baseline", error)))
    assert e.value.code == 2
    out = capsys.readouterr().out
    assert f"garden-club: {line}" in out and "spent $0.00; logs in" in out
    assert "sk-" not in out and "wxyz" not in out


def test_sigterm_takes_the_interrupted_path(tmp_path):
    """A stopped background task sends SIGTERM; the run must still print its spend and folder, and exit 130-style."""
    script = (
        "import asyncio, sys\n"
        "from lsd import cli\n"
        "from tests.fakes import fake_llm\n"
        "def factory(cfg, semaphore):\n"
        "    def make(log_path):\n"
        "        llm = fake_llm(cfg, log_path)\n"
        "        async def block(*a, **k):\n"
        "            print('ready', flush=True)\n"
        "            await asyncio.sleep(60)\n"
        "        llm.call = block\n"
        "        return llm\n"
        "    return make\n"
        "cli.api_llms = factory\n"
        f"cli.main(['ideate', {str(BRIEF_PATH)!r}])\n"
    )
    env = {**os.environ, "LSD_HOME": str(tmp_path / "home"), "OPENAI_API_KEY": "test"}
    p = subprocess.Popen([sys.executable, "-c", script], env=env, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "ready"
    p.send_signal(signal.SIGTERM)
    out, err = p.communicate(timeout=30)
    assert "garden-club: interrupted; spent $0.00; logs in " in out
    assert "KeyboardInterrupt" in err and p.returncode != 0
