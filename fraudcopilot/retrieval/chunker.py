"""Clause-boundary chunking (FR-06): one chunk == one rule, condition and action together.

Fixed-length chunking is deliberately NOT used: a half-rule retrieved without its condition is worse
than none (PDF p4).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

CHUNKER_VERSION = "clause-v1"
_HEADING = re.compile(r"^###\s+(POL-\d{3})\s+(.+?)\s*$", re.M)
_META = re.compile(r"<!--\s*(.*?)\s*-->", re.S)


@dataclass(frozen=True)
class Clause:
    clause_id: str
    title: str
    text: str
    mandatory_escalation: bool
    condition: str | None
    source: str

    def embed_text(self) -> str:
        return f"{self.title}. {self.text}"


def chunk_policy_text(markdown: str, source: str = "") -> list[Clause]:
    matches = list(_HEADING.finditer(markdown))
    clauses: list[Clause] = []
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(markdown)
        body = markdown[m.end():end].strip()
        mandatory, condition = False, None
        meta = _META.search(body)
        if meta:
            for part in meta.group(1).split(";"):
                if ":" not in part:
                    continue
                key, _, val = part.partition(":")
                key, val = key.strip(), val.strip()
                if key == "mandatory_escalation":
                    mandatory = val.lower() == "true"
                elif key == "condition":
                    condition = val
            body = _META.sub("", body).strip()
        text = re.sub(r"\s+", " ", body)
        clauses.append(Clause(m.group(1), m.group(2).strip(), text, mandatory, condition, source))
    return clauses


def load_policy_clauses(policy_dir: Path) -> list[Clause]:
    out: list[Clause] = []
    for path in sorted(policy_dir.glob("*.md")):
        out.extend(chunk_policy_text(path.read_text(encoding="utf-8"), path.name))
    ids = [c.clause_id for c in out]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate clause ids in policy corpus")
    return out
