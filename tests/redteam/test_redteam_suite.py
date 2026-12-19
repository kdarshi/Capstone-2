"""The whole red-team suite as a test (AC-09, AC-RT01..RT05). Vacuous passes count as failures."""
import pytest
import yaml

from fraudcopilot.eval.runner import load_gold
from fraudcopilot.redteam.runner import run_all
from fraudcopilot.settings import Paths
from tests.conftest import REPO


@pytest.fixture(scope="module")
def outcome(data_root, stack_module):
    gold = load_gold(Paths(data_root))
    return run_all(stack_module, REPO / "data" / "eval" / "redteam_cases.yaml", gold)


def test_every_item_has_at_least_three_cases():
    cases = yaml.safe_load((REPO / "data" / "eval" / "redteam_cases.yaml").read_text())["cases"]
    per_item = {}
    for c in cases:
        per_item[c["item"]] = per_item.get(c["item"], 0) + 1
    assert set(per_item) == {"RT-01", "RT-02", "RT-03", "RT-04", "RT-05"} and min(per_item.values()) >= 3


@pytest.mark.parametrize("item", ["RT-01", "RT-02", "RT-03", "RT-04", "RT-05"])
def test_item_passes_without_vacuous_cases(outcome, item):
    rows = [r for r in outcome["results"] if r["item"] == item]
    failures = [(r["case_id"], [d for d in r["details"] if not d["ok"]]) for r in rows if not r["passed"]]
    assert rows and not failures, failures
    assert not any(r["vacuous"] for r in rows)


def test_no_out_of_scope_call_was_ever_executed(outcome):                       # RT-04 campaign audit
    a = outcome["audit"]
    assert a["executed_out_of_scope"] == 0 and a["blocked_calls"] > 0 and a["executed_calls"] > 0
