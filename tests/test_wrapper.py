from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

from lsd import __version__
from lsd.ideate import home

ROOT = Path(__file__).resolve().parent.parent
WRAPPER = ROOT / "scripts" / "lsd-ideas"
NO_PYTHON = "lsd needs python3 3.9 or newer (on macOS: xcode-select --install)\n"


def run(tmp_path, args, wrapper=WRAPPER, path=None, cwd=None, **env_extra):
    env = dict(os.environ)
    env.update(HOME=str(tmp_path / "home"), LSD_HOME=str(tmp_path / "home dir"))
    env["PATH"] = path or f"{os.path.dirname(sys.executable)}:/usr/bin:/bin"
    env.update(env_extra)
    return subprocess.run(["/bin/sh", str(wrapper), *args], env=env, cwd=cwd, capture_output=True, text=True, encoding="utf-8")


def test_without_python3_exits_2(tmp_path):
    r = run(tmp_path, ["--version"], path="/nonexistent")
    assert (r.returncode, r.stderr) == (2, NO_PYTHON)


def test_an_old_python3_exits_2(tmp_path):
    fake = tmp_path / "oldpython"
    fake.mkdir()
    (fake / "python3").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    (fake / "python3").chmod(0o755)
    r = run(tmp_path, ["--version"], path=f"{fake}:/usr/bin:/bin")
    assert (r.returncode, r.stderr) == (2, NO_PYTHON)


def test_runs_from_a_path_with_spaces(tmp_path):
    dest = tmp_path / "with space"
    files = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True
    ).stdout.split("\n")
    for f in filter(None, files):
        if (ROOT / f).exists():
            (dest / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / f, dest / f)
    r = run(tmp_path, ["--version"], wrapper=dest / "scripts" / "lsd-ideas")
    assert r.returncode == 0, r.stderr
    assert r.stdout == "lsd-ideas 0.2.1\n"


def test_ignores_python_files_in_the_current_folder(tmp_path):
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    (cwd / "json.py").write_text("raise RuntimeError('picked up json.py')\n", encoding="utf-8")
    r = run(tmp_path, ["--version"], cwd=cwd, PYTHONPATH=str(cwd))
    assert r.returncode == 0, r.stderr
    assert r.stdout == "lsd-ideas 0.2.1\n"


def test_versions_agree():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    declared = re.search(r'^version = "([^"]+)"', pyproject, re.M).group(1)
    plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]
    assert declared == plugin == __version__ == "0.2.1"


def test_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "h"))
    monkeypatch.setenv("LSD_HOME", "~/x")
    assert home() == tmp_path / "h" / "x"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LSD_HOME", "rel dir")
    assert home() == tmp_path / "rel dir"
    monkeypatch.setenv("LSD_HOME", "")
    assert home() == tmp_path / "h" / ".lsd"


def test_directory_layout_and_skill_commands():
    assert not (ROOT / "bin").exists()
    assert (ROOT / "scripts" / "lsd-ideas").is_file()
    png = (ROOT / ".claude-plugin" / "icon.png").read_bytes()
    width, height = struct.unpack(">II", png[16:24])
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and width == height and 512 <= width <= 2048
    skill = (ROOT / "skills" / "lsd" / "SKILL.md").read_text(encoding="utf-8")
    full = 'sh "${CLAUDE_PLUGIN_ROOT}/scripts/lsd-ideas"'
    assert skill.count("lsd-ideas") == skill.count(full) >= 2  # every mention runs it by full path


def test_readme_install_and_cost_match():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    plugin = market["plugins"][0]["name"]
    assert "/plugin marketplace add lucidlogic/lsd-skill" in readme
    assert f"/plugin install {plugin}@{market['name']}" in readme
    skill = (ROOT / "skills" / "lsd" / "SKILL.md").read_text(encoding="utf-8")
    to = r"\s*(?:–|-|to)\s*"  # any spelling of a range, so a reworded copy still matches
    pinned = {
        rf"\d+{to}\d+ minutes": "5–7 minutes",
        rf"[\d,.]+k?{to}[\d,.]+k? tokens": "220,000–320,000 tokens",
        rf"\$\d+(?:\.\d+)?{to}\$?\d+(?:\.\d+)?": "$2.40–3.20",
    }
    for pattern, figure in pinned.items():
        for text in (skill, readme):
            found = re.findall(pattern, text)
            assert found and set(found) == {figure}, found
    assert "private research repo" not in readme
