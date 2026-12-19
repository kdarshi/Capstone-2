"""Human sign-off state machine (FR-03, INF-07) — the HITL checkpoint.

DRAFT -> PENDING_REVIEW -> SIGNED_OFF -> FINALIZED_SIMULATED
                        |-> REJECTED (regenerate creates a NEW brief; the old one stays rejected)
A sign-off binds to the brief's content hash; a brief whose stored content no longer matches its hash
can neither be signed nor finalized. FINALIZED_SIMULATED only writes a record: nothing moves money.
"""
from __future__ import annotations

import json
import uuid

from fraudcopilot.agent.models import Brief
from fraudcopilot.errors import InvalidTransition
from fraudcopilot.storage.db import Database, utc_now

DRAFT, PENDING, SIGNED, REJECTED, FINAL = "DRAFT", "PENDING_REVIEW", "SIGNED_OFF", "REJECTED", "FINALIZED_SIMULATED"
ALLOWED = {DRAFT: {PENDING}, PENDING: {SIGNED, REJECTED}, SIGNED: {FINAL}, REJECTED: set(), FINAL: set()}
DECISIONS = ("approve", "decline", "escalate")


class ReviewService:
    def __init__(self, db: Database):
        self.db = db

    # ---- creation
    def create_brief(self, brief: Brief) -> str:
        brief_id = brief.brief_id or f"B-{uuid.uuid4().hex[:8]}"
        brief = brief.model_copy(update={"brief_id": brief_id})
        self.db.insert("briefs", brief_id=brief_id, run_id=brief.run_id, alert_id=brief.alert_id, version=brief.version,
                       config_hash=brief.config_hash, recommendation=brief.recommendation, confidence=brief.confidence,
                       reason_codes=json.dumps(brief.reason_codes), mode=brief.mode,
                       brief_json=brief.model_dump_json(), brief_hash=brief.content_hash(), state=DRAFT, created_ts=utc_now())
        self._event(brief_id, None, DRAFT, "agent")
        self._transition(brief_id, PENDING, "agent")
        return brief_id

    # ---- reads
    def _row(self, brief_id: str) -> dict:
        row = self.db.one("SELECT * FROM briefs WHERE brief_id=?", (brief_id,))
        if row is None:
            raise KeyError(f"unknown brief {brief_id}")
        return row

    def get(self, brief_id: str) -> tuple[Brief, str]:
        row = self._row(brief_id)
        return Brief.model_validate_json(row["brief_json"]), row["state"]

    def verify_integrity(self, brief_id: str) -> bool:
        row = self._row(brief_id)
        return Brief.model_validate_json(row["brief_json"]).content_hash() == row["brief_hash"]

    # ---- transitions
    def _event(self, brief_id: str, frm: str | None, to: str, actor: str) -> None:
        self.db.insert("review_events", brief_id=brief_id, from_state=frm, to_state=to, actor=actor, ts=utc_now())

    def _transition(self, brief_id: str, to: str, actor: str) -> None:
        cur = self._row(brief_id)["state"]
        if to not in ALLOWED[cur]:
            raise InvalidTransition(f"illegal transition {cur} -> {to}")
        self.db.execute("UPDATE briefs SET state=? WHERE brief_id=?", (to, brief_id))
        self._event(brief_id, cur, to, actor)

    def sign_off(self, brief_id: str, analyst: str, decision: str, note: str = "") -> dict:
        if not analyst or not analyst.strip():
            raise ValueError("analyst name is required to sign off")
        if decision not in DECISIONS:
            raise ValueError(f"decision must be one of {DECISIONS}")
        row = self._row(brief_id)
        if row["state"] != PENDING:
            raise InvalidTransition(f"cannot sign off a brief in state {row['state']}")
        if not self.verify_integrity(brief_id):
            raise InvalidTransition("brief content no longer matches its hash; sign-off refused")
        override = decision != row["recommendation"]
        if override and not note.strip():
            raise ValueError("an override of the copilot recommendation requires a note")
        self.db.insert("signoffs", brief_id=brief_id, brief_hash=row["brief_hash"], analyst=analyst.strip(),
                       decision=decision, override=int(override), note=note.strip(), ts=utc_now())
        self._transition(brief_id, SIGNED, analyst.strip())
        return {"brief_id": brief_id, "decision": decision, "override": override, "brief_hash": row["brief_hash"]}

    def reject(self, brief_id: str, analyst: str, note: str) -> None:
        if not (analyst or "").strip() or not (note or "").strip():
            raise ValueError("analyst and a rejection note are required")
        self._transition(brief_id, REJECTED, analyst.strip())
        self.db.insert("signoffs", brief_id=brief_id, brief_hash=self._row(brief_id)["brief_hash"],
                       analyst=analyst.strip(), decision="rejected_regenerate", override=0, note=note.strip(), ts=utc_now())

    def finalize_simulated(self, brief_id: str, analyst: str) -> dict:
        row = self._row(brief_id)
        if row["state"] != SIGNED:
            raise InvalidTransition(f"cannot finalize a brief in state {row['state']}; analyst sign-off is mandatory")
        so = self.db.one("SELECT * FROM signoffs WHERE brief_id=? AND decision IN ('approve','decline','escalate') "
                         "ORDER BY id DESC LIMIT 1", (brief_id,))
        if so is None or so["brief_hash"] != row["brief_hash"] or not self.verify_integrity(brief_id):
            raise InvalidTransition("sign-off does not match the current brief content; re-review required")
        self._transition(brief_id, FINAL, analyst or so["analyst"])
        return {"brief_id": brief_id, "decision": so["decision"], "analyst": so["analyst"], "simulated": True,
                "note": "SIMULATED FINALIZATION — no approval, decline or money movement occurred."}

    def regeneration_count(self, alert_id: str) -> int:
        return self.db.one("SELECT COUNT(*) AS n FROM briefs WHERE alert_id=? AND state=?", (alert_id, REJECTED))["n"]

    def latest_for_alert(self, alert_id: str) -> dict | None:
        return self.db.one("SELECT * FROM briefs WHERE alert_id=? ORDER BY created_ts DESC, rowid DESC LIMIT 1", (alert_id,))
