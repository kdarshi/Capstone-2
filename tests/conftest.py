"""Shared fixtures. Synthetic data is generated into a temp tree (deterministic, seed-based)."""
from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fraudcopilot.data.seed import generate  # noqa: E402
from fraudcopilot.data.stores import SimulatedSystems  # noqa: E402
from fraudcopilot.settings import Paths, load_yaml  # noqa: E402
from fraudcopilot.storage.db import Database  # noqa: E402

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def data_root(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("fc_data")
    generate(root)
    return root


@pytest.fixture(scope="session")
def systems(data_root) -> SimulatedSystems:
    return SimulatedSystems(data_root / "data" / "source")


@pytest.fixture()
def db() -> Database:
    d = Database(":memory:")
    yield d
    d.close()


@pytest.fixture()
def v1_cfg() -> dict:
    return copy.deepcopy(load_yaml(REPO / "config" / "agent_v1.yaml"))


@pytest.fixture()
def v2_cfg() -> dict:
    return copy.deepcopy(load_yaml(REPO / "config" / "agent_v2.yaml"))


@pytest.fixture(scope="session")
def gold(data_root) -> dict:
    import json
    return {g["alert_id"]: g for g in json.loads((data_root / "data" / "eval" / "gold_labels.json").read_text())}


# ---------------------------------------------------------------- retrieval + agent stack
@pytest.fixture(scope="session")
def index_env(data_root, tmp_path_factory):
    from fraudcopilot.retrieval.index import build_index
    idx = tmp_path_factory.mktemp("idx") / "index"
    p = Paths(data_root)
    info = build_index(idx, p.policy, p.precedents / "precedents.json")
    return idx, p, info


@pytest.fixture(scope="session")
def retriever(index_env):
    from fraudcopilot.retrieval.index import Retriever
    idx, p, _ = index_env
    return Retriever(idx, p.policy, p.precedents / "precedents.json")


class Stack:
    """Fully wired agent over temp data + in-memory DB. LLM is a scripted httpx transport (tests only)."""

    def __init__(self, systems, retriever, db):
        from fraudcopilot.agent.orchestrator import Agent
        from fraudcopilot.agent.versions import VersionManager
        from fraudcopilot.llm.router import Router
        from fraudcopilot.review.signoff import ReviewService
        from fraudcopilot.tools.injector import FailureInjector
        from fraudcopilot.tools.registry import ToolRegistry
        self.systems, self.db = systems, db
        self.injector = FailureInjector()
        self.registry = ToolRegistry(systems, db, self.injector, retriever)
        self.routing = load_yaml(REPO / "config" / "routing.yaml")
        for k, v in self.routing["models"].items():          # tests exercise tier logic with three distinct test-only models
            v["id"] = f"test/{k}-model"
        self.router = Router(self.routing)
        self.versions = VersionManager(db, REPO / "config", default="v2")
        self.review = ReviewService(db)
        self.agent = Agent(db=db, systems=systems, registry=self.registry, router=self.router,
                           versions=self.versions, review=self.review, injector=self.injector)

    def llm(self, mode="cooperative", **kw):
        from fraudcopilot.llm.openrouter import OpenRouterClient
        from fraudcopilot.redteam.scripted_llm import ScriptedLLM
        script = ScriptedLLM(mode=mode, **kw)
        client = OpenRouterClient("sk-or-test-key-123456", transport=script.transport(), injector=self.injector,
                                  prices={}, retry_sleep_s=0)
        return client, script


@pytest.fixture()
def stack(systems, retriever, db):
    return Stack(systems, retriever, db)


def alert_of(gold, archetype, nth=0):
    ids = sorted(a for a, g in gold.items() if g["archetype"] == archetype)
    return ids[nth]


@pytest.fixture(scope="session")
def real_stack_factory(data_root, index_env):
    """services.build_stack over the temp data tree (real wiring, same as the app and CLI scripts)."""
    import os
    from fraudcopilot.services import build_stack
    cfg_link = data_root / "config"
    if not cfg_link.exists():
        os.symlink(REPO / "config", cfg_link)
    paths = Paths(data_root)
    idx_src = index_env[0]
    if not paths.index.exists():
        os.symlink(idx_src, paths.index)
    return lambda: build_stack(paths, db_path=":memory:")


@pytest.fixture(scope="module")
def stack_module(real_stack_factory):
    return real_stack_factory()
