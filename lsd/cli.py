"""The lsd-ideas command line: `ideate <brief>` runs the idea loop, `--version` prints the version."""
from __future__ import annotations

import argparse
import asyncio
import os
import signal
import sys
from importlib.metadata import version
from pathlib import Path
from typing import Callable, NoReturn

from lsd.brief import load_brief
from lsd.claude import child_env, find_claude, resolve_model
from lsd.config import Config
from lsd.ideate import home, ideate
from lsd.llm import LLM

MakeLLM = Callable[[Path], LLM]


def claude_llms(cfg: Config, claude: str, env: dict[str, str], model: str | None) -> MakeLLM:
    """LLMs that run each call through this `claude` command, with this environment and model."""
    return lambda log_path: LLM(cfg, log_path, claude, env, model)


def _refuse(msg: str) -> NoReturn:
    print(msg, file=sys.stderr)
    raise SystemExit(2)


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="lsd-ideas", description="Four-round idea loop behind the /lsd skill")
    p.add_argument("--version", action="version", version=f"%(prog)s {version('lsd-ideas')}")
    sub = p.add_subparsers(dest="command", required=True)
    idea = sub.add_parser("ideate", help="run the idea loop on a brief and write ideas to ~/.lsd/ideas/<id>/<n>/")
    idea.add_argument("brief", type=Path)
    return p


def _ideate(path: Path, root: Path, cfg: Config) -> int:
    try:
        load_brief(path)
    except (OSError, ValueError) as e:  # missing, a folder, bad JSON, empty, a bad field
        _refuse(f"{path}: can't use it as a brief: {e}")
    try:
        (root / "ideas").mkdir(parents=True, exist_ok=True)
        if not os.access(root / "ideas", os.W_OK | os.X_OK):
            raise PermissionError("not writable")
    except OSError as e:
        _refuse(f"{root}: can't write runs there ({e}); set LSD_HOME to a folder you can write to")
    make_llm = claude_llms(cfg, find_claude(os.environ), child_env(os.environ), resolve_model(os.environ))
    final = asyncio.run(ideate(path, root, cfg, make_llm))
    return 0 if final else 1


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    signal.signal(signal.SIGTERM, signal.default_int_handler)  # a stopped background task takes the Ctrl-C path
    return _ideate(args.brief, home(), Config())
