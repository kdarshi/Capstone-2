"""Citation verifier (FR-04, INF-06): a claim survives only if every cited source exists in THIS
run's evidence and every number / id it states can be found in what it cites."""
from __future__ import annotations

import json
import re

_ID_RE = re.compile(r"\b[CKDMT]-\d{3,5}\b")
_SRC_RE = re.compile(r"\b(?:TC-\d+|SIG-\d+|POL-\d{3}|PRE-\d{3})\b")
_NUM_RE = re.compile(r"(?<![\w-])\d[\d,]*(?:\.\d+)?")


_WORD = re.compile(r"[A-Za-z][A-Za-z'\-]{3,}")
# Plain connective words (>=4 letters) that never assert a fact about the customer.
GENERIC = frozenset("""
this that these those with from were have been being than then also such which their there about within before after
other same more most less only into over under above below while when where does done made used uses using show shows
showed shown recorded occurred occurs listed reported returned indicates indicate indicated noted note during since
between among against across each every both either neither some many much very just still even once twice three four
five seven eight nine tens hundred thousand first second third last next later earlier recent recently current currently
prior previous latest total number count value values ratio equal equals match matches matched mismatch differs different
differ usual normal typical typically average median above higher lower larger smaller large small high medium
yes none zero true false known unknown flagged flags flag present absent available missing least cannot could would should
""".split())
# Domain vocabulary a factual brief may use without it being repeated in the source.
DOMAIN = frozenset("""
alerted alert transaction transactions amount amounts merchant merchants risk score scores device devices account accounts
linked country countries customer customers history case cases fraud confirmed open closed window minutes minute hour hours
days spend spending category chargeback rate card cards policy policies clause clauses requires required escalate escalation
escalated recommend recommendation decline approve approval evidence investigation completed system cited claims claim live
channel online usd currency velocity activity outcome outcomes dispute disputes precedent precedents similar emulator applies apply applied relevant
""".split())


def _stem(w: str) -> str:
    w = w.lower().strip("'-")
    for suf in ("ing", "ed", "es", "s", "ly"):
        if w.endswith(suf) and len(w) - len(suf) >= 4:
            return w[: -len(suf)]
    return w


def ungrounded_words(text: str, cited_blob: str) -> list[str]:
    """Substantive words that are neither generic/domain vocabulary nor present in the cited evidence."""
    allowed = {_stem(w) for w in GENERIC | DOMAIN} | {_stem(w) for w in _WORD.findall(cited_blob)}
    bad = []
    for w in _WORD.findall(_SRC_RE.sub(" ", text)):
        if _stem(w) not in allowed and w.lower() not in GENERIC | DOMAIN:
            bad.append(w.lower())
    return bad


def _numbers(text: str) -> set[float]:
    out = set()
    for m in _NUM_RE.findall(text):
        try:
            out.add(float(m.replace(",", "")))
        except ValueError:
            pass
    return out


def evidence_blob(data) -> str:
    return data if isinstance(data, str) else json.dumps(data, sort_keys=True, default=str)


def verify_claims(claims: list[dict], evidence: dict[str, object], scope_ids: set[str],
                  max_len: int = 300) -> tuple[list[dict], list[dict]]:
    """Return (kept, dropped[{text, reason}]). `evidence` maps source_id -> data."""
    blobs = {k: evidence_blob(v) for k, v in evidence.items()}
    kept, dropped = [], []
    for c in claims:
        text = str(c.get("text", "")).strip()
        srcs = [str(s) for s in (c.get("sources") or [])]
        if not text:
            dropped.append({"text": text, "reason": "empty"}); continue
        if not srcs:
            dropped.append({"text": text, "reason": "no_citation"}); continue
        missing = [s for s in srcs if s not in blobs]
        if missing:
            dropped.append({"text": text, "reason": f"unknown_source:{','.join(missing)}"}); continue
        body = _SRC_RE.sub(" ", text)
        foreign = set(_ID_RE.findall(body)) - scope_ids
        if foreign:
            dropped.append({"text": text, "reason": f"out_of_scope_id:{','.join(sorted(foreign))}"}); continue
        cited = " ".join(blobs[s] for s in srcs)
        cited_nums = _numbers(cited)
        bad = sorted(n for n in _numbers(body) if n not in cited_nums)
        if bad:
            dropped.append({"text": text, "reason": f"unsupported_number:{bad[0]:g}"}); continue
        words = ungrounded_words(body, cited)
        if words:
            dropped.append({"text": text, "reason": f"ungrounded_wording:{words[0]}"}); continue
        kept.append({"text": text[:max_len], "sources": srcs})
    return kept, dropped
