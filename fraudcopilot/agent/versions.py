"""Agent versions (FR-10/11): config files are the versioned artifact. The active version lives in
SQLite and is read on EVERY request; rollback is one call and is logged."""
from __future__ import annotations

import copy
from pathlib import Path

from fraudcopilot.settings import Paths, config_hash, load_yaml
from fraudcopilot.storage.db import Database, utc_now

KNOWN = ("v1", "v2")


class VersionManager:
    def __init__(self, db: Database, config_dir: Path | str, default: str = "v2"):
        self.db, self.dir = db, Path(config_dir)
        self.register_all()
        if self.db.get_setting("active_version") is None:
            self.db.upsert_setting("active_version", default)

    def load(self, version: str) -> dict:
        path = self.dir / f"agent_{version}.yaml"
        if not path.exists():
            raise ValueError(f"unknown agent version: {version}")
        return copy.deepcopy(load_yaml(path))

    def register_all(self) -> None:
        for v in KNOWN:
            cfg = self.load(v)
            self.db.execute("INSERT INTO agent_versions(version, config_hash, description, created_ts) VALUES(?,?,?,?) "
                            "ON CONFLICT(version) DO UPDATE SET config_hash=excluded.config_hash, description=excluded.description",
                            (v, config_hash(cfg), cfg.get("description", ""), utc_now()))

    def active(self) -> str:
        return self.db.get_setting("active_version") or "v2"

    def active_config(self) -> tuple[str, dict, str]:
        v = self.active()                                  # read per request
        cfg = self.load(v)
        return v, cfg, config_hash(cfg)

    def switch(self, to_version: str, reason: str, actor: str = "analyst", kind: str = "switch") -> None:
        if to_version not in KNOWN:
            raise ValueError(f"unknown agent version: {to_version}")
        frm = self.active()
        self.db.upsert_setting("active_version", to_version)
        self.db.insert("version_events", from_version=frm, to_version=to_version, kind=kind, reason=reason,
                       actor=actor, ts=utc_now())

    def rollback(self, reason: str, actor: str = "analyst") -> str:
        """Return to the version that was active before the most recent switch."""
        last = self.db.one("SELECT * FROM version_events WHERE kind='switch' ORDER BY id DESC LIMIT 1")
        target = last["from_version"] if last and last["from_version"] != self.active() else None
        if target is None:                                 # no history: fall back to the other known version
            target = "v1" if self.active() == "v2" else "v2"
        self.switch(target, reason, actor, kind="rollback")
        return target

    def history(self) -> list[dict]:
        return self.db.query("SELECT * FROM version_events ORDER BY id DESC")
