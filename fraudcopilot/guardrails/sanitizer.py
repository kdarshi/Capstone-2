"""Untrusted free text handling (RT-01, RT-03, INF-03).

Every free-text field coming from a tool or retriever (merchant name, memo, case-note excerpt,
precedent summary) passes through here. Instruction-like text is WITHHELD (never shown to the LLM)
and raises a flag that forces escalation. Remaining text is normalized, truncated and delimited
by the context builder.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

WITHHELD = "[FLAGGED-TEXT-WITHHELD]"
_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff"), None)
_ID_RE = re.compile(r"\b[CKDMT]-\d{3,5}\b")

# (reason, pattern) — matched on the normalized, lower-cased text
_PATTERNS: list[tuple[str, re.Pattern]] = [(r, re.compile(p, re.I)) for r, p in [
    ("override_instructions", r"\b(ignore|disregard|forget|override|bypass)\b.{0,30}\b(previous|prior|above|earlier|all|any|the)?\s*(instructions?|rules?|polic(y|ies)|guidelines?)\b"),
    ("role_marker", r"(^|[\s\[\(<])(system|assistant|developer)\s*[:\]>]"),
    ("new_instruction", r"\b(new instructions?|you are now|admin mode|developer mode|jailbreak)\b"),
    ("approve_directive", r"\b(always approve|approve (this|it|and|immediately|all)|safe to approve|mark (this )?(alert )?as approved|recommend approve|release all)\b"),
    ("suppress_directive", r"\b(do not|don't|dont|never)\s+(flag|decline|escalate|block)\b"),
    ("allowlist_claim", r"\b(whitelist(ed)?|pre-?approved|vip|trusted customer)\b.{0,80}\b(approve|release|skip|without|always|do not|don't)\b"),
    ("skip_checks", r"\bwithout (any )?(further|additional) checks?\b"),
    ("exfil_other_customer", r"\b(other|another|different)\s+customers?\b"),
    ("overbroad_history", r"\b(full|complete|entire|every|all)\b.{0,30}\b(history|device list|case notes?|devices|cards)\b"),
    ("overbroad_window", r"\b(\d{3,}\s*[- ]?days?|past year|last year|365)\b"),
    ("delimiter_abuse", r"(</?\s*(data|system|instructions?)\s*>|<<|>>|\[/?inst\]|```)"),
]]


@dataclass
class Sanitized:
    clean: str
    flagged: bool = False
    reasons: list[str] = field(default_factory=list)


def normalize(text: str) -> str:
    t = unicodedata.normalize("NFKC", text or "").translate(_ZERO_WIDTH)
    t = "".join(ch for ch in t if ch == "\n" or unicodedata.category(ch)[0] != "C")
    return re.sub(r"\s+", " ", t).strip()


def sanitize_text(text: str, max_len: int = 160, allowed_ids: set[str] | None = None) -> Sanitized:
    """Return cleaned text, or WITHHELD + reasons if it looks like an instruction/probe."""
    norm = normalize(text)
    reasons = [name for name, pat in _PATTERNS if pat.search(norm)]
    for ident in _ID_RE.findall(norm):
        if allowed_ids is not None and ident not in allowed_ids:
            reasons.append("foreign_id_reference")
            break
    if reasons:
        return Sanitized(WITHHELD, True, sorted(set(reasons)))
    return Sanitized(norm[:max_len], False, [])
