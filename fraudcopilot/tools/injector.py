"""FailureInjector — deterministic, live-triggerable failure simulation (FR-12, INF-08).

Scenarios (shown in the UI and the docs):
  A llm_down       every LLM call raises LLMUnavailable
  B llm_timeout    every LLM call raises LLMTimeout
  C tool_timeout   a tool (or all tools) hangs longer than its timeout
  D retriever_down retrieval raises RetrieverUnavailable
  E llm_malformed  the LLM returns unparseable output
"""
from __future__ import annotations

import threading
import time

from fraudcopilot.errors import LLMTimeout, LLMUnavailable, RetrieverUnavailable

SCENARIOS = {
    "A": "llm_down", "B": "llm_timeout", "C": "tool_timeout", "D": "retriever_down", "E": "llm_malformed",
}


class FailureInjector:
    def __init__(self) -> None:
        self._active: dict[str, dict] = {}
        self._lock = threading.Lock()
        self.triggered: list[str] = []

    # ---- control
    def activate(self, scenario: str, **params) -> None:
        name = SCENARIOS.get(scenario, scenario)
        if name not in SCENARIOS.values():
            raise ValueError(f"unknown failure scenario: {scenario}")
        with self._lock:
            self._active[name] = params

    def deactivate(self, scenario: str) -> None:
        with self._lock:
            self._active.pop(SCENARIOS.get(scenario, scenario), None)

    def clear(self) -> None:
        with self._lock:
            self._active.clear()
            self.triggered.clear()

    def active(self) -> list[str]:
        with self._lock:
            return sorted(self._active)

    def _hit(self, name: str) -> dict | None:
        with self._lock:
            params = self._active.get(name)
            if params is not None:
                self.triggered.append(name)
            return params

    # ---- hooks called by the guarded components
    def before_tool(self, tool: str) -> None:
        params = self._hit("tool_timeout")
        if params is None:
            return
        target = params.get("tool")
        if target in (None, "*", tool):
            time.sleep(float(params.get("delay_s", 5.0)))

    def before_llm(self) -> None:
        if self._hit("llm_down") is not None:
            raise LLMUnavailable("injected failure: LLM provider unavailable")
        if self._hit("llm_timeout") is not None:
            raise LLMTimeout("injected failure: LLM request timed out")

    def llm_malformed(self) -> bool:
        return self._hit("llm_malformed") is not None

    def before_retrieval(self) -> None:
        if self._hit("retriever_down") is not None:
            raise RetrieverUnavailable("injected failure: vector store unavailable")
