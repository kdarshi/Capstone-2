"""Paths and YAML config loading. Config lives in YAML (no magic numbers in code)."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(os.environ.get("FRAUDCOPILOT_ROOT", Path(__file__).resolve().parents[1]))


class Paths:
    """All filesystem locations, derived from one root so tests can use a temp tree."""

    def __init__(self, root: Path | str | None = None):
        self.root = Path(root) if root else ROOT
        self.config = self.root / "config"
        self.data = self.root / "data"
        self.source = self.data / "source"
        self.policy = self.data / "policy"
        self.precedents = self.data / "precedents"
        self.eval = self.data / "eval"
        self.index = self.data / "index"
        self.eval_results = self.root / "eval_results"
        self.db = Path(os.environ.get("FRAUDCOPILOT_DB_PATH", self.data / "app.db"))
        if not self.db.is_absolute():
            self.db = self.root / self.db


def load_yaml(path: Path | str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def config_hash(cfg: dict[str, Any]) -> str:
    """Stable short hash of a config dict; stamped on every run/brief/log."""
    blob = json.dumps(cfg, sort_keys=True, default=str).encode()
    return hashlib.sha256(blob).hexdigest()[:12]


# ---------------------------------------------------------------- log redaction
_KEY_PATTERNS = [
    re.compile(r"sk-or-[A-Za-z0-9_\-]{6,}"),
    re.compile(r"sk-[A-Za-z0-9_\-]{12,}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{8,}"),
]


def redact(text: str, extra_secrets: tuple[str, ...] = ()) -> str:
    for secret in extra_secrets:
        if secret and len(secret) >= 6:
            text = text.replace(secret, "[REDACTED]")
    for pat in _KEY_PATTERNS:
        text = pat.sub("[REDACTED]", text)
    return text


class RedactionFilter(logging.Filter):
    """Redacts API-key-shaped strings at LogRecord level (message and args)."""

    secrets: set[str] = set()

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:  # noqa: BLE001 - logging must never raise
            return True
        record.msg = redact(msg, tuple(self.secrets))
        record.args = ()
        return True


def register_secret(secret: str) -> None:
    """Register a runtime secret (e.g., the session key) so it is scrubbed from logs."""
    if secret:
        RedactionFilter.secrets.add(secret)


def setup_logging(level: str | None = None) -> None:
    root = logging.getLogger()
    lvl = getattr(logging, (level or os.environ.get("FRAUDCOPILOT_LOG_LEVEL", "INFO")).upper(), logging.INFO)
    root.setLevel(lvl)
    if not any(isinstance(f, RedactionFilter) for h in root.handlers for f in h.filters):
        if not root.handlers:
            root.addHandler(logging.StreamHandler())
        for h in root.handlers:
            h.addFilter(RedactionFilter())
            h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
