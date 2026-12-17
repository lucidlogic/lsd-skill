import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WRAPPER = ROOT / "bin" / "lsd-ideas"
BRIEF = ROOT / "tests" / "fixtures" / "garden-club.yaml"


def run(tmp_path, args, wrapper=WRAPPER, path=None):
    env = {k: v for k, v in os.environ.items() if k != "OPENAI_API_KEY"}
    # keep uv's cache usable while HOME moves, so nothing is re-downloaded
    cache = subprocess.run(["uv", "cache", "dir"], capture_output=True, text=True).stdout.strip()
    env.update(HOME=str(tmp_path / "home"), LSD_HOME=str(tmp_path / "home dir"), UV_CACHE_DIR=cache)
    if path:
        env["PATH"] = path
    return subprocess.run([str(wrapper), *args], env=env, capture_output=True, text=True)


def test_without_uv_exits_2_with_the_install_link(tmp_path):
    r = run(tmp_path, ["--version"], path="/usr/bin:/bin")
    assert r.returncode == 2
    assert "https://docs.astral.sh/uv/getting-started/installation/" in r.stderr


def test_runs_from_a_path_with_spaces(tmp_path):
    dest = tmp_path / "with space"
    files = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.split("\n")
    for f in filter(None, files):
        if (ROOT / f).exists():
            (dest / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / f, dest / f)
    r = run(tmp_path, ["--version"], wrapper=dest / "bin" / "lsd-ideas")
    assert r.returncode == 0, r.stderr
    assert "0.1.0" in r.stdout


def test_without_any_key_exits_2(tmp_path):
    r = run(tmp_path, ["ideate", str(BRIEF)])
    assert r.returncode == 2
    assert "OPENAI_API_KEY" in r.stderr
