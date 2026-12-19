"""OpenRouter chat client (httpx). The API key lives only in this object (never logged/persisted)."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import httpx

from fraudcopilot.errors import LLMAuthError, LLMBadResponse, LLMRateLimited, LLMTimeout, LLMUnavailable
from fraudcopilot.settings import redact, register_secret
from fraudcopilot.tools.injector import FailureInjector

BASE_URL = "https://openrouter.ai/api/v1"
log = logging.getLogger(__name__)


@dataclass
class LLMResponse:
    content: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: float
    est_cost: float | None = None       # ESTIMATE from configured prices; None when the model has no price entry


class OpenRouterClient:
    def __init__(self, api_key: str, *, transport: httpx.BaseTransport | None = None, timeout_s: float = 20.0,
                 injector: FailureInjector | None = None, prices: dict | None = None, retry_sleep_s: float = 1.0,
                 base_url: str = BASE_URL):
        if not api_key or not api_key.strip():
            raise LLMAuthError("no OpenRouter API key provided")
        self._key = api_key.strip()
        register_secret(self._key)                        # scrubbed from every log record
        self._client = httpx.Client(base_url=base_url, transport=transport, timeout=timeout_s)
        self.timeout_s, self.injector, self.prices = timeout_s, injector, prices or {}
        self.retry_sleep_s = retry_sleep_s

    def __repr__(self) -> str:                             # never reveal the key
        return "OpenRouterClient(key=***)"

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self._key}", "HTTP-Referer": "https://localhost/fraud-copilot",
                "X-Title": "Fraud Investigation Copilot (synthetic demo)"}

    def _request(self, method: str, path: str, **kw) -> httpx.Response:
        try:
            return self._client.request(method, path, headers=self._headers(), **kw)
        except httpx.TimeoutException as exc:
            raise LLMTimeout(f"OpenRouter request timed out after {self.timeout_s}s") from exc
        except httpx.TransportError as exc:
            raise LLMUnavailable(f"OpenRouter unreachable: {type(exc).__name__}") from exc

    def _check(self, resp: httpx.Response, model: str = "") -> None:
        if resp.status_code in (401, 403):
            raise LLMAuthError("OpenRouter rejected the API key (401/403)")
        if resp.status_code == 429:
            raise LLMRateLimited("OpenRouter rate limit (429)")
        if resp.status_code >= 500:
            raise LLMUnavailable(f"OpenRouter server error ({resp.status_code})")
        if resp.status_code >= 400:
            text = " ".join(redact(resp.text[:1500], (self._key,)).split())
            if "reasons):" in text:                        # lead with the actual reasons, not the boilerplate
                text = text.split("reasons):", 1)[1].strip()
            raise LLMBadResponse(f"OpenRouter error {resp.status_code} for model '{model}': {text[:700]}")

    # ------------------------------------------------------------------
    def chat(self, model: str, messages: list[dict], temperature: float, max_tokens: int,
             json_mode: bool = True) -> LLMResponse:
        if self.injector:
            self.injector.before_llm()
        body = {"model": model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        t0 = time.perf_counter()
        resp = self._request("POST", "/chat/completions", json=body)
        if resp.status_code == 429:                         # one retry, as per the plan
            time.sleep(self.retry_sleep_s)
            resp = self._request("POST", "/chat/completions", json=body)
        self._check(resp, model)
        try:
            payload = resp.json()
            content = payload["choices"][0]["message"]["content"]
            usage = payload.get("usage") or {}
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMBadResponse("OpenRouter returned an unexpected response shape") from exc
        if not isinstance(content, str) or not content.strip():
            raise LLMBadResponse("OpenRouter returned empty content")
        if self.injector and self.injector.llm_malformed():
            content = "<<< garbled model output ::: not json >>>"
        pt, ct = int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0))
        price = self.prices.get(model)
        cost = round((pt * price[0] + ct * price[1]) / 1_000_000, 6) if price else None
        return LLMResponse(content, payload.get("model", model), pt, ct, (time.perf_counter() - t0) * 1000, cost)

    def validate_key(self) -> dict:
        resp = self._request("GET", "/auth/key")
        self._check(resp)
        return resp.json().get("data", {})

    def list_models(self) -> list[str]:
        resp = self._request("GET", "/models")
        self._check(resp)
        return sorted(m["id"] for m in resp.json().get("data", []))
