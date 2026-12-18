"""Talk to Claude Code: find the `claude` command, run one headless call, check the sign-in."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional

BRIEF_ONLY = ("Base everything you write only on the brief and the material in this prompt. Any account or "
              "environment details added around it, such as an email address, a folder path or the platform, "
              "describe the tool, not the person: they say nothing about where the person lives or works, so "
              "leave them out of your reasoning.")
LEAN_FLAGS = ["--tools", "", "--output-format", "json", "--no-session-persistence",
              "--strict-mcp-config", "--setting-sources", "", "--disable-slash-commands"]


class ClaudeMissing(Exception):
    pass


class NotSignedIn(Exception):
    pass


def find_claude(env: Mapping[str, str]) -> str:
    found = shutil.which("claude", path=env.get("PATH"))
    if found:
        return found
    session = env.get("CLAUDE_CODE_EXECPATH")
    if session and os.path.isfile(session) and os.access(session, os.X_OK):
        return session
    raise ClaudeMissing("can't find the claude command on PATH; lsd runs its loop through Claude Code")


def child_env(env: Mapping[str, str]) -> dict:
    out = {k: v for k, v in env.items()
           if k not in ("CLAUDE_CODE_EFFORT_LEVEL", "CLAUDE_CODE_FORCE_SESSION_PERSISTENCE")}
    out["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] = "1"
    out["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
    return out


def resolve_model(env: Mapping[str, str]) -> Optional[str]:
    named = env.get("LSD_MODEL", "").strip()
    if named:
        return named
    exported = env.get("ANTHROPIC_MODEL", "").strip()
    if exported:
        return exported
    config = env.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    try:
        with open(os.path.join(config, "settings.json"), encoding="utf-8") as f:
            model = json.load(f).get("model")
    except (OSError, ValueError, AttributeError):
        return None
    return model if isinstance(model, str) and model else None


def call_argv(claude: str, system: str, schema: dict, effort: str, model: Optional[str]) -> list:
    argv = [claude, "-p", "--system-prompt", system + "\n\n" + BRIEF_ONLY, "--json-schema", json.dumps(schema),
            "--effort", effort, *LEAN_FLAGS]
    if model:
        argv += ["--model", model]
    return argv


async def run(argv: list, stdin: str, env: dict, cwd: Path, timeout: float) -> tuple:
    """Return (exit code, stdout, stderr); on any exception kill the child, await it, re-raise."""
    proc = await asyncio.create_subprocess_exec(
        *argv, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE, env=env, cwd=str(cwd))
    try:
        out, err = await asyncio.wait_for(proc.communicate(stdin.encode("utf-8")), timeout)
    except BaseException:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        await proc.wait()
        raise
    return proc.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


@dataclass(frozen=True)
class Login:
    method: str
    plan: str

    @property
    def per_token(self) -> bool:
        return self.method not in ("claude.ai", "oauth_token")  # setup-token logins need a subscription

    def billing_line(self) -> str:
        if self.per_token:
            return "billing: per-token (%s)" % self.method
        return "billing: plan (%s)" % self.plan


def login(claude: str, env: Mapping[str, str]) -> Login:
    try:
        proc = subprocess.run([claude, "auth", "status", "--json"], env=dict(env), timeout=60,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except subprocess.TimeoutExpired:
        raise NotSignedIn("can't read Claude Code's sign-in status (claude auth status): timed out after 60 s")
    text = proc.stdout.decode("utf-8", "replace")
    try:
        info = json.loads(text)
        if not isinstance(info, dict):
            raise ValueError
    except ValueError:
        lines = (text.strip() or proc.stderr.decode("utf-8", "replace").strip()).splitlines()
        raise NotSignedIn("can't read Claude Code's sign-in status (claude auth status): %s"
                          % (lines[0] if lines else "no output"))
    if not info.get("loggedIn"):
        raise NotSignedIn("Claude Code is not signed in: run /login, then try again")
    method = info.get("authMethod") or "unknown"
    return Login(method, info.get("subscriptionType") or method)
