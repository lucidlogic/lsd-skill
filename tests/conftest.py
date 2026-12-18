from __future__ import annotations

import json
import os
import shlex
import sys
from pathlib import Path

import pytest

from lsd.config import load_config


@pytest.fixture
def cfg():
    return load_config()


class FakeClaude:
    def __init__(self, bin_dir: Path, log: Path, monkeypatch):
        self.bin = bin_dir
        self.path = bin_dir / "claude"
        self.log = log
        self._monkeypatch = monkeypatch

    def calls(self) -> list:
        if not self.log.exists():
            return []
        lines = self.log.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines if line]

    def set(self, **vars) -> None:
        for name, value in vars.items():
            self._monkeypatch.setenv("FAKE_CLAUDE_" + name.upper(), str(value))


@pytest.fixture(autouse=True)
def fake_claude(tmp_path, monkeypatch):
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir()
    script = Path(__file__).resolve().parent / "fake_claude.py"
    shim = bin_dir / "claude"
    shim.write_text(
        "#!/bin/sh\nexec %s %s \"$@\"\n" % (shlex.quote(sys.executable), shlex.quote(str(script))),
        encoding="utf-8",
    )
    shim.chmod(0o755)
    config = tmp_path / "claude-config"
    config.mkdir()
    log = tmp_path / "fake-claude.jsonl"
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.delenv("CLAUDE_CODE_EXECPATH", raising=False)
    monkeypatch.delenv("LSD_MODEL", raising=False)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    monkeypatch.setenv("FAKE_CLAUDE_LOG", str(log))
    return FakeClaude(bin_dir, log, monkeypatch)
