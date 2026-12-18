"""Ideate: method C on a brief, for the /lsd skill. Each run goes to its own ideas/<id>/<n>/ folder."""
from __future__ import annotations

import asyncio
import os
import shutil
import time
from pathlib import Path
from typing import Callable

import openai

from lsd.brief import load_brief
from lsd.config import Config
from lsd.llm import LLM, CallFailed
from lsd.method_c import run_c
from lsd.outcome import Outcome


def home() -> Path:
    """Where runs live: $LSD_HOME, else ~/.lsd."""
    return Path(os.environ.get("LSD_HOME", "~/.lsd")).expanduser()


def _next_dir(root: Path, idea_id: str) -> Path:
    base = Path(root) / "ideas" / idea_id
    taken = [int(p.name) for p in base.glob("*") if p.is_dir() and p.name.isdigit()]
    return base / str(max(taken, default=0) + 1)


async def ideate(path: Path, root: Path, cfg: Config, make_llm: Callable[[Path], LLM]) -> Path | None:
    """Run C on the brief into ideas/<id>/<n>/ and return its final.md, or None if a reply was unusable or no
    candidate passed the finalist gate. Any other error is re-raised once the spend and folder are printed.

    The spend is in that folder's calls.jsonl either way.
    """
    brief = load_brief(path)
    out_dir = _next_dir(root, brief.id)
    out_dir.mkdir(parents=True)
    shutil.copy(path, out_dir / "brief.json")  # the brief may be edited between runs; keep what this one ran on
    llm = make_llm(out_dir / "calls.jsonl")
    out = Outcome()
    start = time.monotonic()
    try:
        await run_c(brief, cfg, llm, out, out_dir)
    except CallFailed as e:
        print(f"{brief.id}: stopped early ({e}); spent ${llm.spent:.2f}; logs in {out_dir}")
        return None
    except (openai.AuthenticationError, openai.PermissionDeniedError) as e:
        # OpenAI's message quotes the key's prefix and tail, so print our own line; nothing was spent
        why = "refused the key (401): check OPENAI_API_KEY" if isinstance(e, openai.AuthenticationError) \
            else f"refused the call (403): this key has no access to {cfg.model}"
        print(f"{brief.id}: OpenAI {why}; spent ${llm.spent:.2f}; logs in {out_dir}")
        raise SystemExit(2) from None
    except BaseException as e:  # an API error or Ctrl-C: say what was spent and where before re-raising
        stopped = isinstance(e, (KeyboardInterrupt, asyncio.CancelledError))  # Ctrl-C arrives as either
        reason = "interrupted" if stopped else f"failed ({type(e).__name__}: {e})"
        print(f"{brief.id}: {reason}; spent ${llm.spent:.2f}; logs in {out_dir}")
        raise
    if not out.finalists:
        print(f"{brief.id}: no candidate passed the finalist gate; spent ${llm.spent:.2f}; logs in {out_dir}")
        return None
    final = out_dir / "final.md"
    print(f"{brief.id}: {len(out.finalists)} ideas in {final} (${llm.spent:.2f}, {time.monotonic() - start:.0f}s)")
    return final
