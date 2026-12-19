"""Context assembly with priority + budget (FR-06, NFR-04).

Order: live tool evidence  ->  policy clauses  ->  precedents. Truncation is explicit and visible;
if REQUIRED evidence was truncated the caller adds EVIDENCE_TRUNCATED (forces escalate).
Every piece of retrieved/tool text is wrapped in delimiters and labelled as DATA.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from fraudcopilot.tools.registry import ToolResult

TRUNC = "[TRUNCATED]"


def _block(kind: str, ident: str, payload, extra: str = "") -> str:
    body = payload if isinstance(payload, str) else json.dumps(payload, separators=(",", ":"), default=str)
    return f"<<DATA {kind} id={ident}{extra}>>\n{body}\n<<END>>"


@dataclass
class Context:
    tools_text: str
    policy_text: str
    precedents_text: str
    truncated: bool = False
    truncated_sources: list[str] = field(default_factory=list)

    def render(self) -> str:
        parts = [("LIVE SYSTEM EVIDENCE (authoritative)", self.tools_text), ("POLICY CLAUSES", self.policy_text),
                 ("PRIOR-CASE PRECEDENTS (context only, never evidence about this customer)", self.precedents_text)]
        return "\n\n".join(f"## {h}\n{t}" for h, t in parts if t)


def _fit_tool_payload(res: ToolResult, remaining: int) -> tuple[str, bool]:
    full = _block("tool", res.source_id, res.data, f" tool={res.tool}")
    if len(full) <= remaining:
        return full, False
    data = json.loads(json.dumps(res.data))
    for key, val in data.items():
        if isinstance(val, list):
            while val and len(_block("tool", res.source_id, data, f" tool={res.tool}")) > remaining:
                val.pop()                                   # drop the oldest rows first (lists are newest-first)
            data[key] = val
    data["_note"] = TRUNC
    blk = _block("tool", res.source_id, data, f" tool={res.tool}")
    return blk[:remaining] if len(blk) > remaining else blk, True


def assemble(results: list[ToolResult], budget: dict, sig_view: dict | None = None) -> Context:
    tools_blocks, truncated, trunc_src = [], False, []
    remaining = int(budget["tools"])
    tool_results = [r for r in results if r.ok and not r.tool.startswith("search_")]
    for r in tool_results:
        blk, cut = _fit_tool_payload(r, remaining)
        remaining -= len(blk)
        tools_blocks.append(blk)
        if cut:
            truncated = True
            trunc_src.append(r.source_id)
    if sig_view:
        tools_blocks.append(_block("derived", "SIG-1", sig_view))
    policy, remaining_p = [], int(budget["policy"])
    for r in results:
        if r.ok and r.tool == "search_policy":
            for c in r.data.get("clauses", []):
                blk = _block("policy", c["clause_id"], c["text"], f" mandatory={str(c['mandatory_escalation']).lower()}")
                if len(blk) > remaining_p:
                    truncated = True
                    trunc_src.append(c["clause_id"])
                    continue
                remaining_p -= len(blk)
                policy.append(blk)
    pre, remaining_r = [], int(budget["precedents"])
    for r in results:
        if r.ok and r.tool == "search_precedents":
            for p in r.data.get("precedents", []):
                blk = _block("precedent", p["precedent_id"], f"outcome={p['outcome']}; {p['summary']}")
                if len(blk) <= remaining_r:
                    remaining_r -= len(blk)
                    pre.append(blk)
    return Context("\n".join(tools_blocks), "\n".join(policy), "\n".join(pre), truncated, trunc_src)
