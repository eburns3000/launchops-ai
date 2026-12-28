import pathlib, sys
from datetime import timedelta
import pytest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"support"))
from world import World, COMMIT
from launchops import engine, scenarios
from launchops.rules import evaluate
from launchops.service import Denied

@pytest.fixture
def w():
    with World() as world:
        yield world

def test_budget_first_reservation_cannot_exceed_cap(w):
    w.submit()
    assert not w.svc.reserve_spend(w.lid,COMMIT,26_000_000,"oversized")
    assert w.svc.state.get("SYSTEM","SPEND") is None

def test_reservation_and_settlement_retry_idempotent(w):
    w.submit()
    for _ in range(2):
        assert w.svc.reserve_spend(w.lid,COMMIT,100000,"review",reservation_id="one")
    assert w.svc.state.get("SYSTEM","SPEND")["micros"]==100000
    assert w.svc.settle_spend(w.lid,COMMIT,100000,2000,"one")
    assert not w.svc.settle_spend(w.lid,COMMIT,100000,2000,"one")
    assert w.svc.state.get("SYSTEM","SPEND")["micros"]==2000

def test_duplicate_reading_settlement_does_not_refund_twice(w):
    w.submit(); w.documents()
    docs=engine.plan_reading(w.svc,w.lid)
    results=[{"document":d,"result":{"ok":True,"concerns":[],"micros":2000}} for d in docs]
    engine.save_readings(w.svc,w.lid,results)
    initial=w.svc.state.get("SYSTEM","SPEND")["micros"]
    engine.save_readings(w.svc,w.lid,results)
    assert initial==6000==w.svc.state.get("SYSTEM","SPEND")["micros"]

def test_provider_overrun_truthfully_recorded_and_suspends(w):
    w.submit()
    assert w.svc.reserve_spend(w.lid,COMMIT,100000,"test",reservation_id="one")
    assert w.svc.settle_spend(w.lid,COMMIT,100000,150000,"one")
    assert w.svc.suspended() and w.svc.state.get("SYSTEM","SPEND")["micros"]==150000

@pytest.mark.parametrize("kind,req,change",[
    ("functional_tests","R03",{"total":100,"passed":95,"critical_total":100,"critical_passed":100}),
    ("access_control","R07",{"routes_declared":2,"routes":[{"route":"GET /a","unsigned_rejected":True,"wrong_role_rejected":True}]*2}),
    ("performance","R09",{"config_sha256":"1"*64}),
    ("performance","R09",{"artifact_sha256":"invalid"}),
    ("performance","R09",{"deployment_contract_sha256":"invalid"}),
])
def test_invalid_machine_evidence_fails_closed(w,kind,req,change):
    w.submit()
    w.machine(kind,req,{**w.GOOD[(kind,req)],**change})
    assert req in w.failing()

def test_future_evidence_fails_closed(w):
    w.submit(); w.pass_time(days=1)
    w.machine("performance","R09",w.GOOD[("performance","R09")])
    w.pass_time(days=-1)
    assert "R09" in w.failing()

def test_mixed_artifacts_cannot_pass(w):
    w.submit(); w.documents()
    w.on_assess=lambda i:w.good_assessment(i,change={"performance":{"artifact_sha256":"e"*64}})
    w.run()
    assert not w.svc.assess(w.lid)["ready"]

def test_arbitrary_infrastructure_parameters_rejected(w):
    assert w.refused(w.submit,config={"JwtIssuer":"https://example.invalid"})

def test_expired_approval_reopens_new_round(w):
    w.to_approval(); w.approve("tech","technical")
    w.pass_time(hours=25); w.approve("biz","business")
    w.run()
    assert w.state()=="TPM_REVIEW"
    w.svc.tpm_decision(w.who("tpm"),w.lid,"route")
    w.approve_both()
    assert not w.refused(w.svc.issue_ticket,w.lid)

def test_unmapped_author_blocks_approval(w):
    w.on_assess=lambda i:w.good_assessment(i,change={"github_commit":{"authors":["dev-gh","unknown:unmapped"]}})
    w.to_approval()
    assert "authors are unknown" in w.refused(w.approve,"tech","technical")

def test_broken_audit_blocks_ticket_redemption(w):
    w.to_approval(); w.approve_both(); ticket=w.svc.issue_ticket(w.lid)
    row=w.actions()[1]; w.svc.audit.table.put(w.lid,row["sk"],{**row,"actor":"changed"})
    assert "audit integrity" in w.redeem(ticket,COMMIT)["error"]

def test_scenario_recommendation_cannot_override_missing_evidence(w):
    w.submit()
    opts={k:{"delay_days":0,"delay_cost_per_day":0,"remediation_cost":0,"incident_probability_pct":0,"incident_impact":0,"customers_affected":0,"assumptions":"illustrative only"} for k in scenarios.OPTIONS}
    data=scenarios.compare(w.svc.assess(w.lid),opts)
    assert data["recommendation"]=="delay" and data["advisory_only"]
    assert [r["eligibility"] for r in data["options"]]==["BLOCKED","REASSESS_SCOPE","REASSESS_SCOPE","ADVISORY_ELIGIBLE"]

def test_scenario_cost_formula_and_unknowns(w):
    w.to_review()
    opts={k:{"delay_days":2,"delay_cost_per_day":100,"remediation_cost":50,"incident_probability_pct":10,"incident_impact":1000,"customers_affected":5,"assumptions":"Owner estimate"} for k in scenarios.OPTIONS}
    data=scenarios.compare(w.svc.assess(w.lid),opts)
    assert data["options"][0]["estimated_cost_usd"]==350
    opts["full"]["incident_impact"]=None
    data=scenarios.compare(w.svc.assess(w.lid),opts)
    assert data["recommendation"] is None and data["options"][0]["estimated_cost_usd"] is None

def test_deployment_is_disabled_by_default(w,monkeypatch):
    w.to_approval(); w.approve_both()
    monkeypatch.setenv("RELEASE_ENABLED","false")
    assert "disabled" in w.refused(w.svc.issue_ticket,w.lid)
    assert w.run()=="WaitForChange" and w.state()=="AWAITING_APPROVAL"
