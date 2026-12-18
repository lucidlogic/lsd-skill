from __future__ import annotations

import asyncio
import json

import pytest

from lsd.claude import call_argv
from lsd.llm import DEADLINE_S, LLM, CallFailed, CallRecord, Usage, summary
from lsd.pool import gather_all
from lsd.prompts import Rendered
from lsd.schemas import BaselineOut
from lsd.shape import json_schema
from tests.fakes import R

OK = {"ideas": ["x"]}
ENV = {"PATH": "/x"}


def reply(code=0, **fields):
    """A `claude -p --output-format json` reply as (exit code, stdout, stderr); a field set to None is left out."""
    body = {
        "type": "result", "subtype": "success", "is_error": False, "result": "ok", "total_cost_usd": 0.01,
        "usage": {"input_tokens": 10, "cache_creation_input_tokens": 100, "cache_read_input_tokens": 5,
                  "output_tokens": 50},
        "modelUsage": {"claude-test-model": {}}, "structured_output": OK,
    } | fields
    return code, json.dumps({k: v for k, v in body.items() if v is not None}), ""


class Runner:
    """Stands in for claude.run: records each call's arguments, then replays the next scripted reply, a
    (code, stdout, stderr) tuple or an exception to raise."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    async def __call__(self, argv, stdin, env, cwd, timeout):
        self.calls.append((argv, stdin, env, cwd, timeout))
        r = self.replies.pop(0)
        if isinstance(r, BaseException):
            raise r
        return r


def make(cfg, tmp_path, runner):
    return LLM(cfg, tmp_path / "c.jsonl", "/x/claude", ENV, "claude-x", runner=runner)


def run(cfg, tmp_path, *replies, **kw):
    """One baseline call on an LLM made inside the running loop, as ideate makes it: (the LLM, the result)."""
    runner = Runner(*replies)

    async def go():
        llm = make(cfg, tmp_path, runner)
        return llm, await llm.call("baseline", R, BaselineOut, **kw)

    return asyncio.run(go())


def logged(tmp_path) -> list[dict]:
    return [json.loads(line) for line in (tmp_path / "c.jsonl").read_text(encoding="utf-8").splitlines()]


def test_request_shape(cfg, tmp_path):
    runner = Runner(reply())

    async def go():
        return await make(cfg, tmp_path, runner).call("baseline", R, BaselineOut)

    assert asyncio.run(go()) == BaselineOut(ideas=["x"])
    ((argv, stdin, env, cwd, timeout),) = runner.calls
    assert argv == call_argv("/x/claude", "sys", json_schema(BaselineOut), "high", "claude-x")
    assert stdin == "user" and env is ENV and cwd == tmp_path and timeout == DEADLINE_S


def test_reply_is_recorded_at_its_api_price(cfg, tmp_path):
    llm, _ = run(cfg, tmp_path, reply())
    (rec,) = llm.records
    assert llm.usage == rec.usage == Usage(input=10, cache_write=100, cache_read=5, output=50)
    assert llm.usage.total == 165 and llm.spent == rec.cost_usd == 0.01
    assert rec.ok and rec.usage_known and rec.model == "claude-test-model" and rec.stop_reason == "success"
    (line,) = logged(tmp_path)
    assert line["usage"] == {"input": 10, "cache_write": 100, "cache_read": 5, "output": 50}
    assert line["cost_usd"] == 0.01 and line["role"] == "baseline" and line["prompt_hash"] == "h"


@pytest.mark.parametrize("result, error", [("Overloaded\nmore", "Overloaded"), ("x" * 400, "x" * 300)])
def test_an_error_reply_is_retried_and_both_are_recorded(cfg, tmp_path, result, error):
    llm, out = run(cfg, tmp_path, reply(1, is_error=True, result=result, structured_output=None), reply())
    assert out == BaselineOut(ideas=["x"]) and llm.retries == 1
    assert [(r.ok, r.attempt) for r in llm.records] == [(False, 1), (True, 2)]
    assert llm.records[0].error == error and llm.spent == pytest.approx(0.02)
    assert len(logged(tmp_path)) == 2


def test_an_error_reply_with_no_result_names_its_subtype(cfg, tmp_path):
    llm, _ = run(cfg, tmp_path, reply(1, is_error=True, result="", subtype="error_max_turns",
                                      structured_output=None), reply())
    assert llm.records[0].error == "Claude Code reported an error (error_max_turns)"


@pytest.mark.parametrize("stdout, stderr", [("", "boom\nx"), ("boom\nx", "")])
def test_output_that_is_not_json_is_recorded_with_unknown_usage(cfg, tmp_path, stdout, stderr):
    llm, out = run(cfg, tmp_path, (1, stdout, stderr), reply())
    assert out == BaselineOut(ideas=["x"]) and llm.retries == 1
    first = llm.records[0]
    assert first.error == "exit 1: boom" and not first.ok
    assert first.usage_known is False and first.cost_usd == 0 and first.usage == Usage()
    assert [r["usage_known"] for r in logged(tmp_path)] == [False, True]


def test_quoted_non_json_output_is_capped_at_300_characters(cfg, tmp_path):
    llm, _ = run(cfg, tmp_path, (1, "y" * 400, ""), reply())
    assert llm.records[0].error == "exit 1: " + "y" * 300


def test_missing_usage_is_unusable_and_missing_counts_are_zero(cfg, tmp_path):
    llm, out = run(cfg, tmp_path, reply(usage=None), reply(usage={"input_tokens": 7, "output_tokens": 3}))
    assert out == BaselineOut(ideas=["x"]) and llm.retries == 1
    first, second = llm.records
    assert not first.ok and first.usage_known is False and first.error
    assert second.ok and second.usage_known and second.usage == Usage(input=7, output=3)


@pytest.mark.parametrize("result, error", [
    ("Refused\nmore", "no structured_output in the reply: Refused"),
    ("", "no structured_output in the reply"),
])
def test_missing_structured_output_is_unusable(cfg, tmp_path, result, error):
    llm, out = run(cfg, tmp_path, reply(structured_output=None, result=result), reply())
    assert out == BaselineOut(ideas=["x"]) and llm.retries == 1
    first = llm.records[0]
    assert not first.ok and first.error == error
    assert first.usage_known and first.cost_usd == 0.01


def test_timeout_is_recorded_and_retried(cfg, tmp_path):
    llm, out = run(cfg, tmp_path, asyncio.TimeoutError(), reply())
    assert out == BaselineOut(ideas=["x"]) and llm.retries == 1
    first = llm.records[0]
    assert (first.ok, first.stop_reason, first.usage_known, first.cost_usd) == (False, "timeout", False, 0)
    assert first.error == "no reply in 1800 s; the call was stopped and its usage is unknown"
    assert [r["stop_reason"] for r in logged(tmp_path)] == ["timeout", "success"]
    assert llm.summary() == ("2 calls, 165 tokens, about $0.01 at API prices; on a Claude plan this counts against "
                             "your usage; usage unknown for 1 calls")


def test_two_failures_raise(cfg, tmp_path):  # output that fails the schema, then validate() raising ValueError
    def v(o):
        raise ValueError("empty")

    with pytest.raises(CallFailed, match="^baseline: "):
        run(cfg, tmp_path, reply(structured_output={"ideas": "not a list"}), reply(structured_output={"ideas": []}),
            validate=v)
    recs = logged(tmp_path)
    assert [(r["ok"], r["attempt"]) for r in recs] == [(False, 1), (False, 2)]
    assert "ideas: expected array" in recs[0]["error"] and recs[1]["error"] == "ValueError: empty"
    assert sum(r["cost_usd"] for r in recs) == pytest.approx(0.02)


def test_validate_bug_propagates_but_is_recorded(cfg, tmp_path):
    def v(o):
        raise KeyError("bug")

    with pytest.raises(KeyError):
        run(cfg, tmp_path, reply(), validate=v)
    assert [(r["ok"], r["error"], r["cost_usd"]) for r in logged(tmp_path)] == [(False, "KeyError: 'bug'", 0.01)]


def test_calls_run_at_most_six_at_a_time(cfg, tmp_path):
    now = peak = 0

    async def runner(argv, stdin, env, cwd, timeout):
        nonlocal now, peak
        now += 1
        peak = max(peak, now)
        await asyncio.sleep(0.01)
        now -= 1
        return reply()

    async def main():  # the LLM, and so its semaphore, is made inside the running loop, as ideate makes it
        llm = make(cfg, tmp_path, runner)
        return await asyncio.gather(*[llm.call("mutate", R, BaselineOut) for _ in range(10)])

    assert len(asyncio.run(main())) == 10 and peak == 6


def test_summary(cfg, tmp_path):
    async def two():
        llm = make(cfg, tmp_path, Runner(reply(), reply()))
        await llm.call("baseline", R, BaselineOut)
        await llm.call("baseline", R, BaselineOut)
        return llm

    llm = asyncio.run(two())
    assert llm.summary() == summary(llm.records) == "2 calls, 330 tokens, about $0.02 at API prices; on a Claude plan this counts against your usage"
    big = CallRecord(role="judge", prompt_hash="h", model="m", usage=Usage(input=1_234_567), cost_usd=1.234,
                     elapsed_s=0.0, stop_reason="success", attempt=1, ok=True)
    assert summary([big]) == "1 calls, 1,234,567 tokens, about $1.23 at API prices; on a Claude plan this counts against your usage"


def test_gather_all_logs_every_sibling_before_a_failure_ends_the_run(cfg, tmp_path):
    """One call in a wave fails at once while its siblings are still in flight. They are billed too, so they must
    reach calls.jsonl before the failure ends the run; a plain asyncio.gather would let asyncio.run cancel them."""

    async def runner(argv, stdin, env, cwd, timeout):
        if stdin == "bad":
            return reply(1, is_error=True, result="no", structured_output=None)
        await asyncio.sleep(0.01)
        return reply()

    async def wave():
        llm = make(cfg, tmp_path, runner)
        await gather_all([llm.call("mutate", Rendered("sys", u, "h"), BaselineOut) for u in ("ok", "bad", "ok")])

    with pytest.raises(CallFailed, match="mutate: no"):
        asyncio.run(wave())
    assert sorted(r["ok"] for r in logged(tmp_path)) == [False, False, True, True]
