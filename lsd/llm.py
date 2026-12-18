"""The only code that runs a model: each call is one headless `claude -p`, metered, logged and retried once.

Each attempt is recorded, at the API price Claude Code reports, before its output is parsed or validated. An
attempt is unusable, and retried once, if it gets no reply by DEADLINE_S, prints something other than JSON, is an
error reply, reports no usage, holds no structured output, or its output fails the schema or `validate`. A timed-out
attempt, or one that printed no JSON, may still have used the plan, but its usage is unknown: it is recorded at $0
with `usage_known` false. A reply without usage keeps its reported cost, also with `usage_known` false.
"""
from __future__ import annotations

import asyncio
import json
import time
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Callable, TypeVar

from lsd.claude import call_argv, run
from lsd.config import Config
from lsd.prompts import Rendered
from lsd.shape import from_json, json_schema

T = TypeVar("T")
ATTEMPTS = 2
DEADLINE_S = 1800  # per attempt; the runner kills the child when it passes


@dataclass
class Usage:
    input: int = 0
    cache_write: int = 0
    cache_read: int = 0
    output: int = 0

    def __add__(self, other: Usage) -> Usage:
        return Usage(*(getattr(self, f.name) + getattr(other, f.name) for f in fields(Usage)))

    @property
    def total(self) -> int:
        return self.input + self.cache_write + self.cache_read + self.output


class CallFailed(Exception):
    pass


@dataclass
class CallRecord:
    role: str
    prompt_hash: str
    model: str
    usage: Usage
    cost_usd: float
    elapsed_s: float
    stop_reason: str
    attempt: int
    ok: bool
    usage_known: bool = True  # false: its tokens are unknown and logged as 0 (a timeout, no JSON, or no usage)
    error: str = ""
    meta: dict = field(default_factory=dict)


def summary(records: list[CallRecord]) -> str:
    tokens = sum(r.usage.total for r in records)
    cost = sum(r.cost_usd for r in records)
    unknown = sum(not r.usage_known for r in records)
    return (f"{len(records)} calls, {tokens:,} tokens, about ${cost:.2f} at API prices; on a Claude plan this counts against your usage"
            + (f"; usage unknown for {unknown} calls" if unknown else ""))


def _first_line(text: str) -> str:
    lines = text.strip().splitlines()
    return lines[0] if lines else ""


def _read(reply: dict, rec: CallRecord, schema: type[T], validate: Callable[[T], None] | None):
    """Fill `rec` from a JSON reply. Return the result (None if unusable) and an exception to raise once `rec` is
    logged (None if there is none)."""
    usage = reply.get("usage")
    rec.usage_known = isinstance(usage, dict)
    if rec.usage_known:  # a missing count is 0
        rec.usage = Usage(*(usage.get(k) or 0 for k in (
            "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")))
    rec.cost_usd = float(reply.get("total_cost_usd") or 0)
    rec.model = ",".join(reply.get("modelUsage") or {})
    rec.stop_reason = str(reply.get("subtype") or "")
    if reply.get("is_error"):
        rec.error = (_first_line(str(reply.get("result") or ""))[:300]
                     or f"Claude Code reported an error ({rec.stop_reason})")
    elif not rec.usage_known:
        rec.error = "no usage in the reply"
    elif reply.get("structured_output") is None:
        said = _first_line(str(reply.get("result") or ""))[:300]
        rec.error = "no structured_output in the reply" + (f": {said}" if said else "")
    else:
        try:
            result = from_json(schema, reply["structured_output"])
            if validate:
                validate(result)
        except ValueError as e:
            rec.error = f"{type(e).__name__}: {e}"
        except Exception as e:  # a bug in validate: the call still used the plan, so it is logged before it propagates
            rec.error = f"{type(e).__name__}: {e}"
            return None, e
        else:
            rec.ok = True
            return result, None
    return None, None


class LLM:
    def __init__(self, cfg: Config, log_path: Path, claude: str, env: dict[str, str], model: str | None, runner=run):
        self.cfg = cfg
        self.log_path = Path(log_path)
        self.claude = claude
        self.env = env
        self.model = model
        self.runner = runner
        self.semaphore = asyncio.Semaphore(cfg.concurrency)  # made here, in the running loop: 3.9 binds it to one
        self.spent = 0.0
        self.usage = Usage()
        self.retries = 0
        self.records: list[CallRecord] = []

    def summary(self) -> str:
        return summary(self.records)

    def _record(self, rec: CallRecord) -> None:
        self.records.append(rec)
        self.spent += rec.cost_usd
        self.usage = self.usage + rec.usage
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(asdict(rec), ensure_ascii=False) + "\n")

    async def call(
        self,
        role: str,
        prompt: Rendered,
        schema: type[T],
        validate: Callable[[T], None] | None = None,
        meta: dict | None = None,
    ) -> T:
        argv = call_argv(self.claude, prompt.system, json_schema(schema), self.cfg.effort, self.model)
        for attempt in range(1, ATTEMPTS + 1):
            if attempt > 1:
                self.retries += 1
            rec = CallRecord(role=role, prompt_hash=prompt.hash, model=self.model or "", usage=Usage(), cost_usd=0.0,
                             elapsed_s=0.0, stop_reason="", attempt=attempt, ok=False, usage_known=False,
                             meta=meta or {})
            result, crash = None, None
            start = time.monotonic()
            try:
                async with self.semaphore:
                    code, out, err = await self.runner(argv, prompt.user, self.env, self.log_path.parent, DEADLINE_S)
            except asyncio.TimeoutError:
                rec.stop_reason = "timeout"
                rec.error = f"no reply in {DEADLINE_S} s; the call was stopped and its usage is unknown"
            else:
                try:
                    reply = json.loads(out)
                    if not isinstance(reply, dict):
                        raise ValueError
                except ValueError:
                    rec.error = f"exit {code}: {(_first_line(err) or _first_line(out))[:300]}"
                else:
                    result, crash = _read(reply, rec, schema, validate)
            rec.elapsed_s = time.monotonic() - start
            self._record(rec)
            if crash:
                raise crash
            if rec.ok:
                return result
        raise CallFailed(f"{role}: {rec.error}")
