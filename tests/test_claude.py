from __future__ import annotations

import asyncio
import json
import os
import subprocess
import time

import pytest

from lsd.claude import (
    BRIEF_ONLY, ClaudeMissing, Login, NotSignedIn, call_argv, child_env, find_claude, login, resolve_model, run,
)

LEAN = ["--tools", "", "--output-format", "json", "--no-session-persistence", "--strict-mcp-config",
        "--setting-sources", "", "--disable-slash-commands"]


def test_finds_claude_on_path(fake_claude):
    assert find_claude({"PATH": str(fake_claude.bin)}) == str(fake_claude.path)


def test_falls_back_to_the_session_binary(fake_claude, tmp_path):
    env = {"PATH": "/nonexistent", "CLAUDE_CODE_EXECPATH": str(fake_claude.path)}
    assert find_claude(env) == str(fake_claude.path)
    plain = tmp_path / "plain"
    plain.write_text("x", encoding="utf-8")
    with pytest.raises(ClaudeMissing):
        find_claude({"PATH": "/nonexistent", "CLAUDE_CODE_EXECPATH": str(plain)})


def test_missing_claude_is_refused():
    with pytest.raises(ClaudeMissing, match="can't find the claude command on PATH"):
        find_claude({"PATH": "/nonexistent"})


def test_child_env():
    env = {"PATH": "p", "ANTHROPIC_API_KEY": "k", "CLAUDE_CODE_EFFORT_LEVEL": "max",
           "CLAUDE_CODE_FORCE_SESSION_PERSISTENCE": "1"}
    assert child_env(env) == {"PATH": "p", "ANTHROPIC_API_KEY": "k",
                              "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
                              "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}


def test_model_order(monkeypatch, tmp_path):
    cfg_dir = tmp_path / "claude-config"
    (cfg_dir / "settings.json").write_text('{"model": "sonnet"}', encoding="utf-8")
    env = {"CLAUDE_CONFIG_DIR": str(cfg_dir)}
    assert resolve_model({**env, "LSD_MODEL": " claude-x "}) == "claude-x"
    assert resolve_model({**env, "LSD_MODEL": ""}) == "sonnet"
    assert resolve_model({**env, "ANTHROPIC_MODEL": "haiku"}) == "haiku"
    assert resolve_model({**env, "ANTHROPIC_MODEL": "haiku", "LSD_MODEL": "claude-x"}) == "claude-x"
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "settings.json").write_text('{"model": "opus"}', encoding="utf-8")
    monkeypatch.delenv("CLAUDE_CONFIG_DIR")
    monkeypatch.setenv("HOME", str(home))
    assert resolve_model({}) == "opus"


@pytest.mark.parametrize("content", [None, "{not json", '{"model": 5}'])
def test_no_model_when_nothing_names_one(tmp_path, content):
    cfg_dir = tmp_path / "claude-config"
    if content is not None:
        (cfg_dir / "settings.json").write_text(content, encoding="utf-8")
    assert resolve_model({"CLAUDE_CONFIG_DIR": str(cfg_dir)}) is None


def test_call_argv():
    base = ["/c", "-p", "--system-prompt", "S\n\n" + BRIEF_ONLY, "--json-schema", '{"type": "object"}',
            "--effort", "high", *LEAN]
    assert call_argv("/c", "S", {"type": "object"}, "high", None) == base
    assert call_argv("/c", "S", {"type": "object"}, "high", "m") == base + ["--model", "m"]
    assert "--bare" not in call_argv("/c", "S", {"type": "object"}, "high", "m")
    assert call_argv("/c", "S", {}, "high", None)[3].endswith(BRIEF_ONLY)


def test_run_passes_stdin_and_returns_output(fake_claude, tmp_path):
    argv = call_argv(str(fake_claude.path), "S", {"properties": {"echo": {}}}, "high", None)
    code, out, _ = asyncio.run(run(argv, "héllo ✓", child_env(os.environ), tmp_path, 30))
    assert code == 0
    assert json.loads(out)["structured_output"] == {"echo": "héllo ✓"}
    assert fake_claude.calls()[0]["cwd"] == str(tmp_path.resolve())


def _gone(pid):
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def _pid(pid_dir):
    files = list(pid_dir.iterdir())
    return int(files[0].name) if files else None


@pytest.fixture
def spawned(monkeypatch):
    """The pids of the children run() starts, taken from the process objects themselves."""
    pids = []
    real = asyncio.create_subprocess_exec

    async def spy(*args, **kwargs):
        proc = await real(*args, **kwargs)
        pids.append(proc.pid)
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spy)
    return pids


def _slow_argv(fake_claude, tmp_path):
    pids = tmp_path / "pids"
    pids.mkdir()
    fake_claude.set(sleep=60, pid_dir=pids)
    return call_argv(str(fake_claude.path), "S", {"properties": {"echo": {}}}, "high", None), pids


def test_run_kills_the_child_on_timeout(fake_claude, tmp_path, spawned):
    argv, pids = _slow_argv(fake_claude, tmp_path)
    with pytest.raises(asyncio.TimeoutError):
        asyncio.run(run(argv, "x", child_env(os.environ), tmp_path, 0.5))
    assert len(spawned) == 1, "run() never started a child"
    _gone(spawned[0])


def test_run_kills_the_child_when_cancelled(fake_claude, tmp_path, spawned):
    argv, pids = _slow_argv(fake_claude, tmp_path)

    async def go():
        task = asyncio.ensure_future(run(argv, "x", child_env(os.environ), tmp_path, 60))
        deadline = time.monotonic() + 20
        while _pid(pids) is None and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(go())
    assert len(spawned) == 1, "run() never started a child"
    _gone(spawned[0])


def test_login_on_a_plan(fake_claude):
    got = login(str(fake_claude.path), os.environ)
    assert got == Login("claude.ai", "pro")
    assert not got.per_token
    assert got.billing_line() == "billing: plan (pro)"


def test_login_with_a_subscription_token_is_a_plan(fake_claude):
    fake_claude.set(auth='{"loggedIn": true, "authMethod": "oauth_token", "subscriptionType": null}')
    got = login(str(fake_claude.path), os.environ)
    assert not got.per_token
    assert got.billing_line() == "billing: plan (oauth_token)"


def test_login_through_a_cloud_provider_is_per_token(fake_claude):
    fake_claude.set(auth='{"loggedIn": true, "authMethod": "third_party", "apiProvider": "bedrock"}')
    assert login(str(fake_claude.path), os.environ).billing_line() == "billing: per-token (third_party)"


def test_login_with_an_api_key(fake_claude):
    fake_claude.set(auth='{"loggedIn": true, "authMethod": "api_key"}')
    got = login(str(fake_claude.path), os.environ)
    assert got.per_token
    assert got.billing_line() == "billing: per-token (api_key)"


def test_signed_out_is_refused(fake_claude):
    fake_claude.set(auth='{"loggedIn": false}')
    with pytest.raises(NotSignedIn) as e:
        login(str(fake_claude.path), os.environ)
    assert str(e.value) == "Claude Code is not signed in: run /login, then try again"


def test_a_hung_status_check_is_refused(monkeypatch):
    def hang(*args, **kwargs):
        raise subprocess.TimeoutExpired("claude", 60)

    monkeypatch.setattr(subprocess, "run", hang)
    with pytest.raises(NotSignedIn) as e:
        login("claude", {})
    assert str(e.value) == ("can't read Claude Code's sign-in status (claude auth status): timed out after 60 s")


def test_unreadable_status_is_refused(fake_claude):
    fake_claude.set(auth="oops")
    with pytest.raises(NotSignedIn, match=r"^can't read Claude Code's sign-in status \(claude auth status\): oops"):
        login(str(fake_claude.path), os.environ)
