"""The only code that talks to the OpenAI API (the Responses API): metering, logging, one retry.

Each attempt is recorded and costed before its output is parsed or validated. An attempt is unusable, and
retried once, if it gets no reply by DEADLINE_S, reports no usage, holds a refusal, did not complete (for
example it stopped at `max_output_tokens` or on `content_filter`), came from a model other than the configured
one, or its text fails the schema or `validate`. The first two may still be billed, but their usage is unknown:
they are recorded at $0 with `usage_known` false.
"""

import asyncio
import time
from pathlib import Path
from typing import Callable, TypeVar

import openai
from openai.lib import type_to_response_format_param
from openai.types.responses import Response, ResponseUsage
from pydantic import BaseModel, ValidationError

from lsd.config import Config, Pricing
from lsd.prompts import Rendered

T = TypeVar("T", bound=BaseModel)
ATTEMPTS = 2
# Per attempt. A long high-effort call must not hit the SDK's 600 s default. The SDK re-sends a request whose read
# times out, unrecorded, though the timed-out attempt may still be billed. So the SDK gets no read timeout: the
# deadline is ours, and an attempt that hits it is recorded and is the call's one retry. Connect keeps the SDK's
# 5 s, to fail fast.
DEADLINE_S = 1800
TIMEOUT = openai.Timeout(None, connect=5.0)


def text_format(schema: type[BaseModel]) -> dict:
    """The Responses API `text.format` for a strict JSON schema built from a pydantic model."""
    js = type_to_response_format_param(schema)["json_schema"]
    return {"type": "json_schema", "name": js["name"], "schema": js["schema"], "strict": True}


class Usage(BaseModel):
    input: int = 0
    cache_write: int = 0
    cache_read: int = 0
    output: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(**{k: getattr(self, k) + getattr(other, k) for k in Usage.model_fields})


def _usage(u: ResponseUsage | None) -> Usage:
    """Map OpenAI usage to ours. Its input_tokens include the tokens read from and written to the cache, so both
    come out of `input` and are priced on their own. Its output_tokens include reasoning. The SDK reads a field
    missing from the reply as None; a missing cache count is 0, so mapping never raises before the call is logged.
    """
    if u is None:
        return Usage()
    details = u.input_tokens_details
    cached = (details.cached_tokens if details else None) or 0
    written = (details.cache_write_tokens if details else None) or 0
    return Usage(input=u.input_tokens - cached - written, cache_read=cached, cache_write=written,
                 output=u.output_tokens)


def _refusal(resp: Response) -> str | None:
    """The text of the first refusal item in the output, if the model refused."""
    return next((c.refusal for item in resp.output if item.type == "message"
                 for c in item.content if c.type == "refusal"), None)


def cost_usd(u: Usage, p: Pricing) -> float:
    return (
        u.input * p.input + u.output * p.output + u.cache_read * p.cache_read + u.cache_write * p.cache_write
    ) / 1e6


class CallFailed(Exception):
    pass


class CallRecord(BaseModel):
    role: str
    prompt_hash: str
    model: str
    usage: Usage
    cost_usd: float
    elapsed_s: float
    stop_reason: str
    attempt: int
    ok: bool
    usage_known: bool = True  # false: billed for all we know, but logged at $0 (a timeout, or no usage reported)
    error: str = ""
    meta: dict = {}


class LLM:
    def __init__(
        self,
        cfg: Config,
        log_path: Path,
        client=None,
        semaphore: asyncio.Semaphore | None = None,
    ):
        self.cfg = cfg
        self.log_path = Path(log_path)
        self.client = client or openai.AsyncOpenAI(max_retries=6)  # reads OPENAI_API_KEY
        self.semaphore = semaphore or asyncio.Semaphore(cfg.concurrency)
        self.spent = 0.0
        self.usage = Usage()
        self.retries = 0
        self.records: list[CallRecord] = []

    def _record(self, rec: CallRecord) -> None:
        self.records.append(rec)
        self.spent += rec.cost_usd
        self.usage = self.usage + rec.usage
        with self.log_path.open("a") as f:
            f.write(rec.model_dump_json() + "\n")

    async def call(
        self,
        role: str,
        prompt: Rendered,
        schema: type[T],
        validate: Callable[[T], None] | None = None,
        meta: dict | None = None,
    ) -> T:
        cfg = self.cfg
        kwargs = dict(  # no temperature or top_p: reasoning models reject sampling parameters
            model=cfg.model,
            instructions=prompt.system,
            input=prompt.user,
            reasoning={"effort": cfg.effort},
            max_output_tokens=cfg.max_tokens,
            text={"format": text_format(schema)},
            store=False,  # briefs are real team work, and a single-turn call needs no stored state
            timeout=TIMEOUT,
        )
        last_error = ""
        for attempt in range(1, ATTEMPTS + 1):
            if attempt > 1:
                self.retries += 1
            start = time.monotonic()
            async with self.semaphore:
                try:
                    async with asyncio.timeout(DEADLINE_S):
                        resp = await self.client.responses.create(**kwargs)
                except TimeoutError:
                    resp = None
            if resp is None:
                last_error = f"no reply in {DEADLINE_S} s; it may still be billed, but its usage is unknown"
                self._record(CallRecord(
                    role=role, prompt_hash=prompt.hash, model=cfg.model, usage=Usage(), cost_usd=0.0,
                    elapsed_s=time.monotonic() - start, stop_reason="timeout", attempt=attempt, ok=False,
                    usage_known=False, error=last_error, meta=meta or {},
                ))
                continue
            usage = _usage(resp.usage)
            refusal = _refusal(resp)
            reason = resp.incomplete_details.reason if resp.incomplete_details else None
            result, error, crash = None, "", None
            if resp.usage is None:
                error = "no usage reported"
            elif refusal is not None:
                error = f"refusal: {refusal}"
            elif resp.status != "completed":
                error = f"status={resp.status}" + (f" ({reason})" if reason else "")
            elif resp.model != cfg.model:
                error = f"unexpected model {resp.model}"
            else:
                try:
                    result = schema.model_validate_json(resp.output_text)
                    if validate:
                        validate(result)
                except (ValidationError, ValueError) as e:
                    result, error = None, f"{type(e).__name__}: {e}"
                except Exception as e:  # bug in validate: still billed, so record before propagating
                    result, error, crash = None, f"{type(e).__name__}: {e}", e
            self._record(
                CallRecord(
                    role=role,
                    prompt_hash=prompt.hash,
                    model=resp.model,
                    usage=usage,
                    cost_usd=cost_usd(usage, cfg.pricing),
                    elapsed_s=time.monotonic() - start,
                    stop_reason="refusal" if refusal is not None else (reason or resp.status or ""),
                    attempt=attempt,
                    ok=result is not None,
                    usage_known=resp.usage is not None,
                    error=error,
                    meta=meta or {},
                )
            )
            if crash:
                raise crash
            if result is not None:
                return result
            last_error = error
        raise CallFailed(f"{role}: {last_error}")
