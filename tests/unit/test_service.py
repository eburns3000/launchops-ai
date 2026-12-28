import json
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "support"))
from world import COMMIT, COMMIT2, World, boto3, engine, handlers  # noqa: E402

from launchops import reader  # noqa: E402
from launchops.service import Service  # noqa: E402


@pytest.fixture
def w():
    with World() as world:
        yield world


def test_test_mode_lets_one_person_approve_but_can_never_release(w):
    w.to_review(who="all", policy_mode="test")
    w.svc.tpm_decision(w.who("all"), w.lid, "route")
    w.approve("all", "technical"), w.approve("all", "business")
    assert w.refused(w.svc.issue_ticket, w.lid)
    w.run()
    assert w.state() == "TEST_COMPLETE" and w.redeemed is None
    assert not w.svc.tickets.t.scan()["Items"]


def test_forced_test_mode_approvals_cannot_become_real(w):
    """Even if someone edits the launch record to say 'enforced', the fingerprint no longer matches."""
    w.to_review(who="all", policy_mode="test")
    w.svc.tpm_decision(w.who("all"), w.lid, "route")
    w.approve("all", "technical"), w.approve("all", "business")
    l = w.svc.launch(w.lid)
    w.svc.state.put(l["pk"], l["sk"], {**l, "policy_mode": "enforced"})
    assert w.refused(w.svc.issue_ticket, w.lid)


def test_policy_must_have_two_roles(w, monkeypatch):
    monkeypatch.setenv("APPROVAL_POLICY", json.dumps({"roles": {"technical": "technical_approver"}, "max_sign_in_age_seconds": 900}))
    with pytest.raises(RuntimeError):
        Service()


def test_old_sign_in_is_refused(w):
    w.to_approval()
    assert w.refused(w.approve, "tech", "technical", None, "approve", 901)
    assert w.refused(w.approve, "tech", "technical", None, "approve", -60)
    assert not w.refused(w.approve, "tech", "technical", None, "approve", 899)


def test_unknown_authors_block_approval(w):
    w.on_assess = lambda i: w.good_assessment(i, change={"github_commit": {"authors": []}})
    w.to_approval()
    assert "authors are unknown" in w.refused(w.approve, "tech", "technical")


def test_approvals_expire_after_a_day(w):
    w.to_approval()
    w.approve("tech", "technical")
    w.pass_time(hours=25)
    w.approve("biz", "business")
    assert w.refused(w.svc.issue_ticket, w.lid)


def test_ticket_expires(w):
    w.to_approval(), w.approve_both()
    w.github.auto_deploy = False
    w.run()
    w.pass_time(minutes=16)
    assert "expired" in w.redeem(__import__("launchops.engine", fromlist=["ticket_for"]).ticket_for(w.svc, w.svc.launch(w.lid))["ticket"], COMMIT)["error"]


@pytest.mark.parametrize("change", [{"detail": {"x": 1}}, {"actor": "someone"}, None])
def test_audit_tampering_is_detected(w, change):
    w.to_review()
    row = w.actions()[3]
    if change:
        w.svc.audit.table.put(w.lid, row["sk"], {**row, **change})
    else:
        w.svc.audit.table.t.delete_item(Key={"pk": w.lid, "sk": row["sk"]})
    assert w.svc.audit.verify(w.lid)[0] is False


def test_zero_and_decimal_details_keep_the_chain_intact(w):
    for v in (0.0, 1.0, 0.25, {"a": [1.0, 2.5]}, None, "é"):
        w.svc.audit.append("X", "T", "me", w.time, {"v": v})
    assert w.svc.audit.verify("X")[0]


def test_spending_stops_before_the_limit_and_warns_first(w):
    w.submit()
    assert w.svc.reserve_spend(w.lid, COMMIT, 1_900_000, "x")
    assert w.actions("SPEND_WARNING")
    assert not w.svc.reserve_spend(w.lid, COMMIT, 100_001, "x")
    assert w.svc.reserve_spend(w.lid, COMMIT, 100_000, "x")
    assert w.svc.state.get("SYSTEM", "SPEND")["micros"] == 2_000_000


def test_a_normal_launch_raises_no_spending_warning(w):
    w.to_review()
    assert not w.actions("SPEND_WARNING")


def test_the_total_warns_once_at_80_percent(w):
    w.svc.state.put("SYSTEM", "SPEND", {"micros": 19_000_000})
    w.to_review()
    assert len(w.actions("SPEND_WARNING")) == 1


def test_total_limit_holds_across_versions(w):
    w.submit()
    results = [w.svc.reserve_spend(w.lid, f"{i:040x}", 1_900_000, "x") for i in range(20)]
    assert results.count(True) == 13 and w.svc.state.get("SYSTEM", "SPEND")["micros"] <= 25_000_000


def test_no_testing_when_the_budget_is_gone(w):
    w.svc.state.put("SYSTEM", "SPEND", {"micros": 24_500_000})
    w.submit()
    w.run()
    assert not w.github.runs and any("spending limit" in str(a["detail"]) for a in w.actions("ESCALATED"))


def test_testing_budget_is_replaced_by_real_use(w):
    w.on_assess = lambda i: w.good_assessment(i, change={"prompt_injection": {"tokens": {"input": 100_000, "output": 50_000}}})
    w.submit(), w.run()
    assert w.svc.state.get("SYSTEM", "SPEND")["micros"] == 700_000
    w.run()
    assert w.svc.state.get("SYSTEM", "SPEND")["micros"] == 700_000


def test_metrics_come_from_the_log(w):
    from launchops.metrics import measure
    w.to_approval(), w.svc.record_time(w.who("tpm"), w.lid, 90, "review", "launchops")
    w.refused(w.approve, "dev", "technical")
    m = measure(w.actions())
    assert m["human_minutes_in_launchops"] == 1.5 and m["human_minutes_manual_baseline"] is None and m["attempts_refused"] == 1 and m["hours_to_release_result"] is None


def test_three_reminders_then_escalation_then_recovery(w):
    w.submit(), w.run()
    for _ in range(4):
        w.pass_time(days=1), w.run()
    assert w.state() == "ESCALATED"
    assert {a["detail"]["number"] for a in w.actions("FOLLOW_UP")} == {1, 2, 3}
    w.good_assessment(), w.documents(), w.run()
    assert w.state() == "TPM_REVIEW"


def test_jira_down_for_good_pauses_and_records_it(w):
    w.jira.down = 999
    w.submit()
    assert w.run() == "PauseBeforeTick" and w.actions("ESCALATED")


def test_failed_workflow_is_not_a_success(w):
    w.github.conclusion = "failure"
    w.to_approval(), w.approve_both()
    for _ in range(3):
        w.run()
    assert w.state() == "FAILED"


def test_reader_refuses_anything_but_the_exact_shape():
    ok = {"stop_reason": "end_turn", "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": '{"concerns": [{"type": "missing", "message": "m", "quote": "abc"}]}'}]}
    assert reader.parse(ok, "xx abc")[0]["quote_found"] is True
    assert reader.parse(ok, "nothing")[0]["quote_found"] is False
    for bad in ({**ok, "stop_reason": "max_tokens"}, {**ok, "stop_reason": "refusal"}, {**ok, "content": [{"type": "text", "text": '{"concerns": [{"type": "approve", "message": "m", "quote": ""}]}'}]}, {**ok, "content": [{"type": "text", "text": "[]"}]}):
        with pytest.raises((ValueError, TypeError, IndexError)):
            reader.parse(bad, "")


# ── through the web handlers ──
def event(route, who, w, body=None, **path):
    a = w.who(who)
    claims = {"token_use": "id", "sub": a["sub"], "email": a["email"].upper(), "email_verified": "true", "cognito:groups": "[" + " ".join(a["groups"]) + "]", "auth_time": str(a["auth_time"]), "custom:github_login": a["github"]}
    return {"routeKey": route, "pathParameters": path, "body": json.dumps(body or {}), "requestContext": {"authorizer": {"jwt": {"claims": claims}}}}


def test_web_view_and_roles(w, monkeypatch):
    monkeypatch.setattr(handlers, "Service", lambda: w.svc)
    w.to_approval()
    r = handlers.api(event("GET /launches/{id}", "tech", w, id=w.lid))
    body = json.loads(r["body"])
    assert r["statusCode"] == 200 and body["audit_intact"] and len(body["requirements"]) == 11 and "requester_sub" not in body["launch"]
    assert handlers.api(event("GET /launches/{id}", "outsider", w, id=w.lid))["statusCode"] == 403
    assert handlers.api(event("GET /launches", "outsider", w))["statusCode"] == 403
    assert handlers.api(event("POST /launches/{id}/time", "tpm", w, {"seconds": 90, "activity": "review", "method": "launchops"}, id=w.lid))["statusCode"] == 200
    assert handlers.approvals(event("POST /launches/{id}/approvals", "tech", w, {"role": "technical", "decision": "approve", "fingerprint": body["fingerprint"]}, id=w.lid))["statusCode"] == 200


def test_web_rejects_bad_tokens_and_hides_errors(w, monkeypatch):
    monkeypatch.setattr(handlers, "Service", lambda: w.svc)
    e = event("GET /launches", "tpm", w)
    e["requestContext"]["authorizer"]["jwt"]["claims"]["token_use"] = "access"
    assert handlers.api(e)["statusCode"] == 403
    e = event("GET /launches", "tpm", w)
    e["requestContext"]["authorizer"]["jwt"]["claims"]["email_verified"] = "false"
    assert handlers.api(e)["statusCode"] == 403
    monkeypatch.setattr(w.svc, "launch", lambda _: 1 / 0)
    r = handlers.api(event("GET /launches/{id}", "tpm", w, id="x"))
    assert r["statusCode"] == 500 and "division" not in r["body"]


def test_submit_starts_exactly_one_workflow(w, monkeypatch):
    monkeypatch.setattr(handlers, "Service", lambda: w.svc)
    iam = boto3.client("iam").create_role(RoleName="r", AssumeRolePolicyDocument="{}")["Role"]["Arn"]
    sf = boto3.client("stepfunctions")
    arn = sf.create_state_machine(name="launchops", definition='{"StartAt":"A","States":{"A":{"Type":"Wait","Seconds":60,"End":true}}}', roleArn=iam)["stateMachineArn"]
    monkeypatch.setenv("STATE_MACHINE_ARN", arn)
    b = {"app": "S", "repo": "eburns3000/SentinelOps", "commit": COMMIT, "environment": "test", "technical_owner": "a@b.c", "business_owner": "d@e.f", "idempotency_key": "same-key-123"}
    first, second = (json.loads(handlers.api(event("POST /launches", "tpm", w, b))["body"]) for _ in range(2))
    assert first["created"] and not second["created"] and first["launch_id"] == second["launch_id"]
    assert len(sf.list_executions(stateMachineArn=arn)["executions"]) == 1


def test_workflow_definition_matches_the_engine():
    asl = json.loads((pathlib.Path(__file__).resolve().parents[2] / "infra/launch.asl.json").read_text())
    named = {c["StringEquals"] for c in asl["States"]["Choose"]["Choices"]}
    source = pathlib.Path(engine.__file__).read_text()
    import re
    assert set(re.findall(r'"next": "([A-Z]+)"', source)) == named
    targets = {s.get("Next") for s in asl["States"].values()} | {c["Next"] for s in asl["States"].values() for c in s.get("Choices", []) + s.get("Catch", [])}
    assert targets - {None, "ReadFailed"} <= set(asl["States"])
