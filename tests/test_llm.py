import asyncio
import json

import httpx2  # a dev dependency: the SDK's public exports include no Response or MockTransport
import openai
import pytest

import lsd.llm as llm_module
from lsd.llm import CallFailed, LLM, Usage, cost_usd, text_format
from lsd.pool import gather_all
from lsd.prompts import Rendered
from lsd.schemas import BaselineOut
from tests.fakes import FakeClient, R, reply

ONE_CALL = (1000 * 5.00 + 500 * 30.00) / 1e6  # a default reply: 1000 input and 500 output tokens
OK = {"ideas": ["x"]}


def run(cfg, tmp_path, replies, **kw):
    client = FakeClient(replies)
    llm = LLM(cfg, tmp_path / "c.jsonl", client=client)
    return llm, client, asyncio.run(llm.call("baseline", R, BaselineOut, **kw))


def logged(tmp_path) -> list[dict]:
    return [json.loads(line) for line in (tmp_path / "c.jsonl").read_text().splitlines()]


def test_cost_usd(cfg):
    u = Usage(input=1_000_000, output=1_000_000, cache_read=1_000_000, cache_write=1_000_000)
    assert cost_usd(u, cfg.pricing) == pytest.approx(5.00 + 30.00 + 0.50 + 5.00)


def test_request_shape(cfg, tmp_path):
    _, c, out = run(cfg, tmp_path, [reply(OK)])
    assert out == BaselineOut(ideas=["x"])
    kw = c.calls[0]
    assert kw.keys() == {"model", "instructions", "input", "reasoning", "max_output_tokens", "text", "store", "timeout"}
    assert kw["model"] == cfg.model and kw["instructions"] == R.system and kw["input"] == R.user
    assert kw["reasoning"] == {"effort": "high"} and kw["max_output_tokens"] == cfg.max_tokens == 64000
    assert kw["text"] == {"format": text_format(BaselineOut)}
    assert kw["text"]["format"]["type"] == "json_schema" and kw["text"]["format"]["strict"] is True
    assert kw["store"] is False  # briefs are real team work, and a single-turn call needs no stored state
    # a long high-effort call must not hit the SDK's 600 s default, but a dead connection should still fail fast;
    # the read deadline is ours, so the SDK never re-sends a timed-out (maybe billed) request
    assert kw["timeout"].read is None and llm_module.DEADLINE_S >= 1200 and kw["timeout"].connect == 5.0
    assert not {"temperature", "top_p", "top_logprobs", "seed", "frequency_penalty", "presence_penalty"} & kw.keys()


def test_text_format_is_strict_json_schema():
    f = text_format(BaselineOut)
    assert f["type"] == "json_schema" and f["name"] == "BaselineOut" and f["strict"] is True
    assert f["schema"]["additionalProperties"] is False and f["schema"]["required"] == ["ideas"]


def test_cache_tokens_come_out_of_input_at_their_own_prices(cfg, tmp_path):
    # input_tokens (1000) includes the 400 read from and the 100 written to the cache
    llm, _, _ = run(cfg, tmp_path, [reply(OK, inp=1000, cached=400, cache_write=100, out=500)])
    rec = llm.records[0]
    assert rec.usage == Usage(input=500, cache_read=400, cache_write=100, output=500)
    assert rec.cost_usd == pytest.approx((500 * 5.00 + 400 * 0.50 + 100 * 5.00 + 500 * 30.00) / 1e6)
    assert llm.spent == pytest.approx(rec.cost_usd) and llm.usage == rec.usage
    assert rec.ok and rec.stop_reason == "completed" and rec.model == cfg.model
    assert logged(tmp_path)[0]["usage"] == {"input": 500, "cache_write": 100, "cache_read": 400, "output": 500}


@pytest.mark.parametrize("missing, usage", [
    ("input_tokens_details", Usage(input=1000, cache_read=0, cache_write=0, output=500)),
    ("cached_tokens", Usage(input=900, cache_read=0, cache_write=100, output=500)),
    ("cache_write_tokens", Usage(input=600, cache_read=400, cache_write=0, output=500)),
])
def test_missing_cache_counts_are_zero(cfg, tmp_path, missing, usage):
    """The SDK reads a field missing from the reply as None. A missing cache count is 0, not a crash that loses
    the billed attempt before it is logged."""
    r = reply(OK, inp=1000, cached=400, cache_write=100)
    if missing == "input_tokens_details":
        r.usage.input_tokens_details = None
    else:
        setattr(r.usage.input_tokens_details, missing, None)
    llm, _, out = run(cfg, tmp_path, [r])
    assert out == BaselineOut(ideas=["x"]) and llm.records[0].usage == usage
    assert logged(tmp_path)[0]["usage_known"] is True


def test_refusal_then_success_counts_both(cfg, tmp_path):
    llm, _, out = run(cfg, tmp_path, [reply("", refusal="I can't help with that."), reply(OK)])
    assert out == BaselineOut(ideas=["x"])
    assert llm.retries == 1 and [r.ok for r in llm.records] == [False, True]
    first = llm.records[0]
    assert first.stop_reason == "refusal" and first.error == "refusal: I can't help with that."
    assert llm.spent == pytest.approx(2 * ONE_CALL)
    assert len(logged(tmp_path)) == 2


@pytest.mark.parametrize("reason", ["max_output_tokens", "content_filter"])
def test_incomplete_then_success_counts_both(cfg, tmp_path, reason):
    # the text parses, so only the status makes the first response unusable
    llm, _, out = run(cfg, tmp_path, [reply(OK, status="incomplete", reason=reason), reply(OK)])
    assert out == BaselineOut(ideas=["x"])
    assert llm.retries == 1 and [r.ok for r in llm.records] == [False, True]
    assert llm.records[0].stop_reason == reason and llm.records[0].error == f"status=incomplete ({reason})"
    assert llm.spent == pytest.approx(2 * ONE_CALL)


def test_wrong_model_is_unusable(cfg, tmp_path):
    llm, _, _ = run(cfg, tmp_path, [reply(OK, model="gpt-5.5"), reply(OK)])
    assert llm.retries == 1 and [r.ok for r in llm.records] == [False, True]
    assert llm.records[0].model == "gpt-5.5" and llm.records[0].error == "unexpected model gpt-5.5"
    assert llm.spent == pytest.approx(2 * ONE_CALL)


def test_missing_usage_is_recorded_and_unusable(cfg, tmp_path):
    llm, _, _ = run(cfg, tmp_path, [reply(OK, usage=False), reply(OK)])
    assert llm.retries == 1 and [r.ok for r in llm.records] == [False, True]
    assert llm.records[0].error == "no usage reported" and llm.records[0].cost_usd == 0
    assert [r["usage_known"] for r in logged(tmp_path)] == [False, True]  # its $0 is not a price


def test_reply_without_usage_is_logged_before_the_call_fails(cfg, tmp_path):
    """The real SDK reads a reply with no `usage` key as None; both attempts reach calls.jsonl before CallFailed."""
    body = reply(OK).to_dict()
    del body["usage"]
    client = openai.AsyncOpenAI(api_key="test", max_retries=0, http_client=httpx2.AsyncClient(
        transport=httpx2.MockTransport(lambda request: httpx2.Response(200, json=body))))
    llm = LLM(cfg, tmp_path / "c.jsonl", client=client)
    with pytest.raises(CallFailed, match="baseline: no usage reported"):
        asyncio.run(llm.call("baseline", R, BaselineOut))
    assert [(r["attempt"], r["ok"], r["usage_known"], r["cost_usd"]) for r in logged(tmp_path)] == [
        (1, False, False, 0.0), (2, False, False, 0.0)]


def test_two_failures_raise(cfg, tmp_path):  # JSON that fails the schema, then validate() raising ValueError
    def v(o):
        raise ValueError("empty")

    with pytest.raises(CallFailed, match="baseline: ValueError: empty"):
        run(cfg, tmp_path, [reply({"ideas": "not a list"}), reply({"ideas": []})], validate=v)
    recs = logged(tmp_path)
    assert [r["ok"] for r in recs] == [False, False] and [r["attempt"] for r in recs] == [1, 2]
    assert recs[0]["error"].startswith("ValidationError:") and recs[1]["error"] == "ValueError: empty"
    assert sum(r["cost_usd"] for r in recs) == pytest.approx(2 * ONE_CALL)


def test_refusal_then_incomplete_raise(cfg, tmp_path):
    with pytest.raises(CallFailed, match="status=incomplete"):
        run(cfg, tmp_path, [reply("", refusal="no"), reply("{\"ideas\": [", status="incomplete",
                                                              reason="max_output_tokens")])
    recs = logged(tmp_path)
    assert [r["stop_reason"] for r in recs] == ["refusal", "max_output_tokens"] and not any(r["ok"] for r in recs)
    assert sum(r["cost_usd"] for r in recs) == pytest.approx(2 * ONE_CALL)


def test_validate_bug_propagates_but_is_recorded(cfg, tmp_path):
    def v(o):
        raise KeyError("bug")

    client = FakeClient([reply(OK)])
    llm = LLM(cfg, tmp_path / "c.jsonl", client=client)
    with pytest.raises(KeyError):
        asyncio.run(llm.call("baseline", R, BaselineOut, validate=v))
    assert len(llm.records) == 1 and not llm.records[0].ok and llm.records[0].error == "KeyError: 'bug'"
    assert llm.spent == pytest.approx(ONE_CALL)
    assert len(logged(tmp_path)) == 1


def test_default_client_retries_transport_errors(cfg, tmp_path, monkeypatch):
    made = []
    monkeypatch.setattr(openai, "AsyncOpenAI", lambda **kw: made.append(kw) or "client")
    assert LLM(cfg, tmp_path / "c.jsonl").client == "client"
    assert made == [{"max_retries": 6}]


def test_real_sdk_sends_the_request_and_parses_the_reply(cfg, tmp_path):
    """The real AsyncOpenAI over a mock transport: the SDK accepts every argument, and its parsed reply works."""
    sent = []

    def handler(request):
        sent.append(request)
        return httpx2.Response(200, json=reply(OK, cached=400, cache_write=100).to_dict())

    client = openai.AsyncOpenAI(api_key="test", max_retries=0,
                                http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)))
    llm = LLM(cfg, tmp_path / "c.jsonl", client=client)
    assert asyncio.run(llm.call("baseline", R, BaselineOut)) == BaselineOut(ideas=["x"])
    (req,) = sent
    assert req.method == "POST" and req.url.path == "/v1/responses"
    assert req.extensions["timeout"]["read"] is None and req.extensions["timeout"]["connect"] == 5.0
    assert json.loads(req.content) == {
        "model": cfg.model, "instructions": R.system, "input": R.user, "reasoning": {"effort": "high"},
        "max_output_tokens": 64000, "text": {"format": text_format(BaselineOut)}, "store": False,
    }
    assert llm.records[0].ok and llm.records[0].usage == Usage(input=500, cache_read=400, cache_write=100, output=500)


def test_timeout_is_recorded_and_not_resent_by_the_sdk(cfg, tmp_path, monkeypatch):
    """A request with no reply by the deadline may still be billed. The real SDK, even at max_retries=6, sends it
    once per attempt; each timed-out attempt is logged, and the second ends the call.

    The SDK must get no read timeout of its own: with one, even the deadline's 1800 s, it could time out first and
    re-send the request unrecorded. The deadline is shortened here, so that is checked on what the SDK sent."""
    monkeypatch.setattr(llm_module, "DEADLINE_S", 0.05)
    sent = []

    async def hang(request):
        sent.append(request)
        await asyncio.sleep(60)

    client = openai.AsyncOpenAI(api_key="test", max_retries=6,
                                http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(hang)))
    llm = LLM(cfg, tmp_path / "c.jsonl", client=client)
    with pytest.raises(CallFailed, match="baseline: no reply in 0.05 s; it may still be billed"):
        asyncio.run(llm.call("baseline", R, BaselineOut))
    assert len(sent) == 2 and llm.retries == 1
    assert [(r.extensions["timeout"]["read"], r.extensions["timeout"]["connect"]) for r in sent] == [(None, 5.0)] * 2
    recs = logged(tmp_path)
    assert [(r["attempt"], r["ok"], r["stop_reason"], r["model"], r["usage_known"]) for r in recs] == [
        (1, False, "timeout", cfg.model, False), (2, False, "timeout", cfg.model, False)]


def test_gather_all_logs_every_sibling_before_a_failure_ends_the_run(cfg, tmp_path):
    """One call in a wave fails at once while its siblings are still in flight. They are billed too, so they must
    reach calls.jsonl before the failure ends the run; a plain asyncio.gather would let asyncio.run cancel them."""

    class Client(FakeClient):
        async def create(self, **kwargs):
            if kwargs["input"] == "bad":
                return reply("", refusal="no")
            await asyncio.sleep(0.01)
            return reply(OK)

    llm = LLM(cfg, tmp_path / "c.jsonl", client=Client([]))
    wave = [llm.call("mutate", Rendered("sys", u, "h"), BaselineOut) for u in ("ok", "bad", "ok")]
    with pytest.raises(CallFailed, match="mutate: refusal: no"):
        asyncio.run(gather_all(wave))
    assert sorted(r["ok"] for r in logged(tmp_path)) == [False, False, True, True]
