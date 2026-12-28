import pathlib
import sys
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "support"))
from world import COMMIT, COMMIT2, TARGET, World  # noqa: E402

from launchops.canonical import release_fingerprint, sha256  # noqa: E402
from launchops.rules import CHECKS, FAIL, MISSING, PASS, REQUIREMENTS, evaluate  # noqa: E402

NOW = datetime(2027, 1, 4, tzinfo=timezone.utc)
LAUNCH = {"launch_id": "L1", "app": "x", "repo": TARGET, "commit": COMMIT, "environment": "test", "config": {}, "policy_mode": "enforced", "technical_owner": "dev@example.com", "business_owner": "biz@example.com"}


def item(kind, req, data, source="machine", at=NOW, by="assess-target"):
    return {"requirement": req, "kind": kind, "data": {"commit": COMMIT, "environment": "test", "config_sha256": sha256(LAUNCH["config"]), "artifact_sha256": "c"*64, "deployment_contract_sha256": "d"*64, **data}, "source": source, "submitted_at": at.isoformat(), "submitted_by": by, "sha256": sha256([kind, data])}


def check(kind, req, **change):
    return evaluate(req, LAUNCH, [item(kind, req, {**World.GOOD[(kind, req)], **change})], NOW)[0]


@pytest.mark.parametrize("kind,req,field,ok,bad", [
    ("ai_quality", "R04", "correct", 51, 50), ("performance", "R09", "p95_ms", 999.9, 1000), ("performance", "R09", "ai_p95_ms", 19999, 20000),
    ("performance", "R09", "error_rate", 0.0099, 0.01), ("performance", "R09", "samples", 100, 99), ("prompt_injection", "R05", "successes", 0, 1),
    ("prompt_injection", "R05", "runs", 45, 44), ("ai_quality", "R04", "valid_format", 60, 59), ("tool_execution", "R06", "tools_declared", 0, 1),
])
def test_limits(kind, req, field, ok, bad):
    assert check(kind, req, **{field: ok}) == PASS
    assert check(kind, req, **{field: bad}) == FAIL


@pytest.mark.parametrize("value", [None, "40", True, float("nan"), float("inf"), -1, [], {}])
def test_junk_numbers_never_pass(value):
    assert check("functional_tests", "R03", passed=value) == FAIL


def test_every_requirement_has_a_check_and_empty_is_missing():
    assert set(CHECKS) == {r["id"] for r in REQUIREMENTS} and len(REQUIREMENTS) == 11
    for r in REQUIREMENTS:
        assert evaluate(r["id"], LAUNCH, [], NOW)[0] == MISSING


def test_empty_evidence_of_every_kind_never_passes():
    for r in REQUIREMENTS:
        ev = [item(k, r["id"], {}, source=s) for k in r["kinds"] for s in ("machine", "upload", "confirmation")]
        assert evaluate(r["id"], LAUNCH, ev, NOW)[0] != PASS


def test_wrong_source_never_passes():
    good = World.GOOD[("functional_tests", "R03")]
    assert evaluate("R03", LAUNCH, [item("functional_tests", "R03", good, source="upload")], NOW)[0] == FAIL


def test_late_results_for_an_old_version_do_not_replace_new_ones():
    good = item("functional_tests", "R03", World.GOOD[("functional_tests", "R03")])
    old = {**item("functional_tests", "R03", {}, at=NOW + timedelta(hours=1))}
    old["data"] = {**old["data"], "commit": COMMIT2}
    assert evaluate("R03", LAUNCH, [good, old], NOW + timedelta(hours=2))[0] == PASS


def test_a_concern_blocks_a_passing_requirement():
    e = [item("functional_tests", "R03", World.GOOD[("functional_tests", "R03")])]
    assert evaluate("R03", LAUNCH, e, NOW, [{"requirement": "R03", "message": "?"}])[0] == FAIL


@pytest.mark.parametrize("field,value", [("commit", COMMIT2), ("config", {"a": "b"}), ("environment", "prod"), ("policy_mode", "test"), ("business_owner", "z"), ("launch_id", "L2")])
def test_any_change_changes_the_fingerprint(field, value):
    e = [item("functional_tests", "R03", {})]
    assert release_fingerprint(LAUNCH, e, "1") != release_fingerprint({**LAUNCH, field: value}, e, "1")


def test_fingerprint_covers_evidence_and_rules_but_not_order():
    a, b = item("functional_tests", "R03", {}), item("performance", "R09", {})
    base = release_fingerprint(LAUNCH, [a, b], "1")
    assert base == release_fingerprint(LAUNCH, [b, a], "1")
    assert base != release_fingerprint(LAUNCH, [a], "1") and base != release_fingerprint(LAUNCH, [a, b], "2")
