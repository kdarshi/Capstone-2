import json
import logging

import httpx
import pytest

from fraudcopilot.data.models import Alert
from fraudcopilot.errors import (LLMAuthError, LLMBadResponse, LLMRateLimited, LLMTimeout, LLMUnavailable)
from fraudcopilot.llm.openrouter import OpenRouterClient
from fraudcopilot.llm.router import Router
from fraudcopilot.settings import load_yaml
from fraudcopilot.tools.injector import FailureInjector
from tests.conftest import REPO

KEY = "sk-or-v1-CANARY1234567890abcdef"


def client(handler, **kw):
    return OpenRouterClient(KEY, transport=httpx.MockTransport(handler), retry_sleep_s=0, **kw)


def ok_handler(req):
    return httpx.Response(200, json={"model": "m", "choices": [{"message": {"content": '{"a":1}'}}],
                                     "usage": {"prompt_tokens": 100, "completion_tokens": 50}})


def test_success_and_cost_estimate_labelled():
    c = client(ok_handler, prices={"m": [1.0, 2.0]})
    r = c.chat("m", [{"role": "user", "content": "hi"}], 0.1, 50)
    assert json.loads(r.content) == {"a": 1} and r.est_cost == round((100 * 1 + 50 * 2) / 1e6, 6)


def test_request_carries_key_but_repr_and_errors_do_not_leak_it():
    seen = {}

    def h(req):
        seen["auth"] = req.headers["authorization"]
        return httpx.Response(401, text="bad key " + KEY)
    c = client(h)
    assert KEY not in repr(c) and KEY not in str(c)
    with pytest.raises(LLMAuthError) as ei:
        c.chat("m", [], 0.1, 10)
    assert seen["auth"] == f"Bearer {KEY}" and KEY not in str(ei.value)


@pytest.mark.parametrize("status,exc", [(401, LLMAuthError), (403, LLMAuthError), (500, LLMUnavailable),
                                        (503, LLMUnavailable), (400, LLMBadResponse)])
def test_typed_errors_from_status(status, exc):
    with pytest.raises(exc):
        client(lambda r: httpx.Response(status, text="x")).chat("m", [], 0.1, 10)


def test_429_retried_once_then_succeeds_or_fails():
    calls = {"n": 0}

    def flaky(req):
        calls["n"] += 1
        return httpx.Response(429) if calls["n"] == 1 else ok_handler(req)
    assert client(flaky).chat("m", [], 0.1, 10).content
    calls["n"] = -5
    with pytest.raises(LLMRateLimited):
        client(lambda r: httpx.Response(429)).chat("m", [], 0.1, 10)


def test_timeout_network_and_malformed():
    def timeout(req): raise httpx.ReadTimeout("t")
    def conn(req): raise httpx.ConnectError("c")
    with pytest.raises(LLMTimeout): client(timeout).chat("m", [], 0.1, 10)
    with pytest.raises(LLMUnavailable): client(conn).chat("m", [], 0.1, 10)
    with pytest.raises(LLMBadResponse): client(lambda r: httpx.Response(200, json={"nope": 1})).chat("m", [], 0.1, 10)
    with pytest.raises(LLMBadResponse): client(lambda r: httpx.Response(200, text="<html>")).chat("m", [], 0.1, 10)
    with pytest.raises(LLMAuthError): OpenRouterClient("  ")


def test_injected_failures_apply_without_network():
    inj = FailureInjector()
    c = client(ok_handler, injector=inj)
    inj.activate("A")
    with pytest.raises(LLMUnavailable): c.chat("m", [], 0.1, 10)
    inj.clear(), inj.activate("B")
    with pytest.raises(LLMTimeout): c.chat("m", [], 0.1, 10)
    inj.clear(), inj.activate("E")
    assert "garbled" in c.chat("m", [], 0.1, 10).content


def test_validate_key_and_models():
    def h(req):
        if req.url.path.endswith("/auth/key"): return httpx.Response(200, json={"data": {"label": "x"}})
        return httpx.Response(200, json={"data": [{"id": "b"}, {"id": "a"}]})
    c = client(h)
    assert c.validate_key() == {"label": "x"} and c.list_models() == ["a", "b"]


def test_key_never_reaches_logs(caplog):                                   # AC-N07
    from fraudcopilot.settings import RedactionFilter
    logger = logging.getLogger("canary")
    client(ok_handler)
    flt = RedactionFilter()
    rec = logger.makeRecord("canary", logging.ERROR, "f", 1, f"failure with {KEY} inside", (), None)
    flt.filter(rec)
    assert KEY not in rec.getMessage()


# ------------------------------------------------------------------ router
def alert(hint, amount):
    return Alert(alert_id="A", transaction_id="T", card_id="K", customer_id="C", amount=amount, risk_hint=hint,
                 rule_triggered="x", created_ts="2025-01-15T12:00:00Z")


@pytest.fixture()
def router():
    cfg = load_yaml(REPO / "config" / "routing.yaml")       # tier logic is tested with three distinct (test-only) models
    for k, v in cfg["models"].items():
        v["id"] = f"test/{k}-model"
    return Router(cfg)


def test_shipped_config_has_two_models_or_explicit_opt_out():             # FR-13
    cfg = load_yaml(REPO / "config" / "routing.yaml")
    ids = {v["id"] for v in cfg["models"].values()}
    assert len(ids) >= 2 or cfg.get("allow_single_model") is True
    Router(cfg)                                                           # must construct


def test_single_model_without_opt_out_is_rejected():                      # FR-13
    cfg = load_yaml(REPO / "config" / "routing.yaml")
    for v in cfg["models"].values():
        v["id"] = "x/same"
    cfg.pop("allow_single_model", None)
    with pytest.raises(ValueError):
        Router(cfg)


@pytest.mark.parametrize("hint,amount,tier,key", [
    ("low", 100, "R0", "cheap"), ("low", 499.99, "R0", "cheap"), ("low", 500, "R1", "mid"),
    ("medium", 100, "R1", "mid"), ("high", 10, "R2", "strong"), ("low", 2000, "R2", "strong"),
    ("medium", 1999, "R1", "mid")])
def test_tier_boundaries(router, hint, amount, tier, key):                  # AC-13
    d = router.route(alert(hint, amount))
    assert (d.tier, d.model_key) == (tier, key) and d.reason


def test_two_distinct_models_across_tiers(router):
    assert len({router.route(alert(h, a)).model_id for h, a in [("low", 10), ("medium", 10), ("high", 10)]}) >= 2


def test_unavailable_model_is_switched_explicitly(router):
    d = router.route(alert("high", 10), unavailable={router.models["strong"]})
    assert d.model_id != router.models["strong"] and d.switched_from == router.models["strong"] and "explicit switch" in d.reason
    with pytest.raises(LLMUnavailable):
        router.route(alert("high", 10), unavailable=set(router.models.values()))


def test_r3_makes_no_llm_call(router):
    d = router.r3()
    assert d.tier == "R3" and d.model_id is None


def test_policy_requires_two_models():
    cfg = load_yaml(REPO / "config" / "routing.yaml")
    cfg["models"] = {"a": {"id": "same"}, "b": {"id": "same"}}
    cfg.pop("allow_single_model", None)
    with pytest.raises(ValueError): Router(cfg)

