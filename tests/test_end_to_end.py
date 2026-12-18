"""The real LLM against the fake `claude`: nothing in cli is patched."""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from lsd.claude import BRIEF_ONLY
from lsd.cli import main
from tests.fakes import BRIEF_PATH

ROOT = Path(__file__).resolve().parent.parent
FIRST = "Café — ✓ "


@pytest.fixture
def brief(tmp_path, monkeypatch):
    data = json.loads(BRIEF_PATH.read_text(encoding="utf-8"))
    data["intent"] = FIRST + data["intent"]
    path = tmp_path / "brief.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("LSD_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("LSD_MODEL", "claude-x")
    return path


def model_calls(fake_claude):
    return [c for c in fake_claude.calls() if "-p" in c["argv"]]


def test_a_run_goes_end_to_end_through_claude(brief, tmp_path, fake_claude, capsys, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_EFFORT_LEVEL", "max")
    monkeypatch.setenv("CLAUDE_CODE_FORCE_SESSION_PERSISTENCE", "1")
    assert main(["ideate", str(brief)]) == 0
    calls = model_calls(fake_claude)
    assert len(calls) == 29  # 1 baseline + 4 rounds of 6 mutates and 1 judge
    run_dir = (tmp_path / "home" / "ideas" / "garden-club" / "1").resolve()
    for c in calls:
        assert c["argv"][c["argv"].index("--model") + 1] == "claude-x"
        assert c["argv"][c["argv"].index("--system-prompt") + 1].endswith(BRIEF_ONLY)
        assert Path(c["cwd"]).resolve() == run_dir
        assert c["env"]["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] == "1"
        assert c["env"]["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1"
        assert "CLAUDE_CODE_EFFORT_LEVEL" not in c["env"]
        assert "CLAUDE_CODE_FORCE_SESSION_PERSISTENCE" not in c["env"]
    baseline = next(c for c in calls if c["role"] == "baseline")
    assert "Café — ✓" in baseline["argv"][baseline["argv"].index("--system-prompt") + 1]
    assert "idea ✓" in (run_dir / "final.md").read_text(encoding="utf-8")
    out = capsys.readouterr().out
    assert out.startswith("billing: plan (pro)\nmodel: claude-x\n")
    assert re.fullmatch(r"garden-club: 3 ideas in .+final\.md \(\d+ min, 29 calls, 4,640 tokens, "
                        r"about \$0\.29 at API prices; on a Claude plan this counts against your usage\)", out.splitlines()[-1])


def test_a_usage_limit_mid_run_exits_1_with_claudes_message(brief, fake_claude, capsys):
    fake_claude.set(fail_role="judge", fail_result="You've hit your limit · resets 5pm")
    assert main(["ideate", str(brief)]) == 1
    assert "stopped early (judge: You've hit your limit · resets 5pm); used 0 min, " in capsys.readouterr().out


def test_an_unusable_model_stops_after_the_baseline(brief, fake_claude, capsys):
    message = "There's an issue with the selected model (claude-x)."
    fake_claude.set(fail_role="baseline", fail_result=message)
    assert main(["ideate", str(brief)]) == 1
    assert len(model_calls(fake_claude)) == 2
    assert message in capsys.readouterr().out


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_stopping_the_run_kills_every_claude_child(brief, tmp_path):
    pids_dir = tmp_path / "pids"
    pids_dir.mkdir()
    env = dict(os.environ, FAKE_CLAUDE_SLEEP_ROLE="mutate", FAKE_CLAUDE_SLEEP="60",
               FAKE_CLAUDE_PID_DIR=str(pids_dir))
    code = f"import sys; from lsd.cli import main; sys.exit(main(['ideate', {str(brief)!r}]))"
    proc = subprocess.Popen([sys.executable, "-c", code], cwd=ROOT, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
    pids = []
    try:
        deadline = time.time() + 30
        while time.time() < deadline and len(list(pids_dir.iterdir())) < 7:  # the baseline's, then six mutates
            time.sleep(0.1)
        pids = [int(p.name) for p in pids_dir.iterdir()]
        assert len(pids) == 7, "the six mutate children never started"
        proc.send_signal(signal.SIGTERM)
        out, _ = proc.communicate(timeout=30)
        assert "interrupted; used" in out
        assert proc.returncode == -signal.SIGINT  # killed by SIGINT, which a shell reports as exit 130
        deadline = time.time() + 10
        while time.time() < deadline and any(alive(p) for p in pids):
            time.sleep(0.1)
        assert not [p for p in pids if alive(p)]
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.communicate()
        for p in pids:
            try:
                os.kill(p, signal.SIGKILL)
            except ProcessLookupError:
                pass
