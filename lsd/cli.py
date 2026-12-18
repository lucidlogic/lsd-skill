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

import openai

from lsd.brief import load_brief
from lsd.config import Config, load_config
from lsd.ideate import home, ideate
from lsd.llm import LLM

MakeLLM = Callable[[Path], LLM]


def api_llms(cfg: Config, semaphore: asyncio.Semaphore) -> MakeLLM:
    """LLMs on the real API that share one client and one concurrency limit."""
    client = openai.AsyncOpenAI(max_retries=6)  # transport retries, so an overload spike can't burn a run's retry
    return lambda log_path: LLM(cfg, log_path, client=client, semaphore=semaphore)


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
    if not os.environ.get("OPENAI_API_KEY"):
        _refuse("OPENAI_API_KEY is not set: export it before starting Claude Code")
    try:
        (root / "ideas").mkdir(parents=True, exist_ok=True)
        if not os.access(root / "ideas", os.W_OK | os.X_OK):
            raise PermissionError("not writable")
    except OSError as e:
        _refuse(f"{root}: can't write runs there ({e}); set LSD_HOME to a folder you can write to")
    final = asyncio.run(ideate(path, root, cfg, api_llms(cfg, asyncio.Semaphore(cfg.concurrency))))
    return 0 if final else 1


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    signal.signal(signal.SIGTERM, signal.default_int_handler)  # a stopped background task takes the Ctrl-C path
    return _ideate(args.brief, home(), load_config())
