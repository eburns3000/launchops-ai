"""A simulated world for tests: real LaunchOps code and the real workflow definition,
with moto standing in for AWS and small fakes standing in for Jira, GitHub and Claude.
Nothing that passes here proves a real integration works."""
import json
import os
import pathlib
import sys
from datetime import datetime, timedelta, timezone

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
TARGET = "eburns3000/SentinelOps"
STACK = "sentinelops-test"
os.environ.update({
    "RELEASE_ENABLED": "true", "AWS_DEFAULT_REGION": "us-east-1", "AWS_ACCESS_KEY_ID": "testing", "AWS_SECRET_ACCESS_KEY": "testing",
    "STATE_TABLE": "state", "APPROVALS_TABLE": "approvals", "TICKETS_TABLE": "tickets", "AUDIT_TABLE": "audit", "EVIDENCE_BUCKET": "evidence",
    "TARGETS": json.dumps({TARGET: {"environment": "test", "stack": STACK}}),
    "STATE_MACHINE_ARN": "arn:aws:states:us-east-1:123456789012:stateMachine:launchops",
    "JIRA_BASE_URL": "https://jira.invalid", "JIRA_PROJECT": "LAUNCH", "LAUNCHOPS_REPO": "eburns3000/launchops-ai",
    "DEPLOY_ROLE_ARN": "arn:aws:iam::123456789012:role/launchops-target-deploy",
})
os.environ.pop("AWS_SESSION_TOKEN", None)

import boto3  # noqa: E402
from moto import mock_aws  # noqa: E402

from launchops import engine, handlers
from launchops.canonical import sha256  # noqa: E402
from launchops.clients import ServiceError  # noqa: E402
from launchops.service import Denied, Service  # noqa: E402

COMMIT, COMMIT2 = "a" * 40, "b" * 40
PEOPLE = {
    "tpm": ("tpm@example.com", ["tpm"], "tpm-gh"),
    "tech": ("tech@example.com", ["technical_approver"], "tech-gh"),
    "biz": ("biz@example.com", ["business_approver"], "biz-gh"),
    "dev": ("dev@example.com", ["technical_approver"], "dev-gh"),
    "both": ("both@example.com", ["technical_approver", "business_approver"], "both-gh"),
    "all": ("all@example.com", ["tpm", "technical_approver", "business_approver"], "all-gh"),
    "outsider": ("out@example.com", [], "out-gh"),
}


class FakeJira:
    def __init__(self):
        self.issues, self.comments, self.down, self.lose_reply = {}, [], 0, 0

    def _up(self):
        if self.down:
            self.down -= 1
            raise ServiceError("HTTP 503 from jira.invalid")

    def find(self, label):
        self._up()
        return next((k for k, v in self.issues.items() if v["label"] == label), None)

    def create(self, summary, text, label, owner, due, defect):
        self._up()
        key = f"LAUNCH-{len(self.issues) + 1}"
        self.issues[key] = {"summary": summary, "label": label, "owner": owner, "defect": defect}
        if self.lose_reply:  # Jira made the issue, but we never heard back
            self.lose_reply -= 1
            raise ServiceError("TimeoutError reaching jira.invalid")
        return key, True

    def comment(self, key, text):
        self._up()
        self.comments.append((key, text))


class FakeGitHub:
    def __init__(self, world):
        self.w, self.runs, self.down, self.auto_deploy, self.conclusion = world, [], 0, True, "success"

    def dispatch(self, workflow, marker, inputs):
        if self.down:
            self.down -= 1
            raise ServiceError("TimeoutError reaching api.github.com")
        if any(r["marker"] == marker and r["workflow"] == workflow for r in self.runs):
            return
        self.runs.append({"id": len(self.runs) + 1, "workflow": workflow, "marker": marker, "inputs": inputs})
        if workflow == "assess-target.yml" and self.w.on_assess:
            self.w.on_assess(inputs)
        if workflow == "release-target.yml" and self.auto_deploy:
            self.w.redeemed = self.w.redeem(engine.ticket_for(self.w.svc, self.w.svc.launch(inputs["launch_id"]))["ticket"], inputs["commit"], inputs["repo"], len(self.runs))

    def run(self, run_id):
        return {"status": "completed", "conclusion": self.conclusion}


class World:
    def __enter__(self):
        self.mock = mock_aws()
        self.mock.start()
        db = boto3.client("dynamodb")
        for t in ("state", "approvals", "tickets", "audit"):
            db.create_table(TableName=t, BillingMode="PAY_PER_REQUEST", KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
                            AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}, {"AttributeName": "sk", "AttributeType": "S"}])
        boto3.client("s3").create_bucket(Bucket="evidence")
        self.time = datetime(2027, 1, 4, 9, 0, tzinfo=timezone.utc)
        self.jira, self.github = FakeJira(), FakeGitHub(self)
        self.claude = lambda d, data: {"ok": True, "concerns": [], "micros": 2000}
        self.on_assess = self.good_assessment
        self.observed = {"health_status": 200, "unsigned_status": 401}
        self.redeemed, self.errors = None, []
        self.svc = Service(now=lambda: self.time)
        return self

    def __exit__(self, *_):
        self.mock.stop()

    def pass_time(self, **kw):
        self.time += timedelta(**kw)

    def who(self, name, signed_in_ago=60):
        email, groups, gh = PEOPLE[name]
        return {"sub": "sub-" + name, "email": email, "groups": groups, "github": gh, "auth_time": int(self.time.timestamp()) - signed_in_ago}

    # ── people ──
    def submit(self, who="tpm", key="launch-key-1", **changes):
        body = {"app": "SentinelOps", "repo": TARGET, "commit": COMMIT, "environment": "test", "technical_owner": "dev@example.com", "business_owner": "biz@example.com", **changes}
        l, _ = self.svc.submit(self.who(who), body, key)
        self.lid = l["launch_id"]
        return l

    def refused(self, fn, *a, **k):
        """Run something that should be refused and return the reason, or None if it was allowed."""
        try:
            fn(*a, **k)
            return None
        except Denied as d:
            return str(d)

    def documents(self, skip=()):
        up = lambda who, r, k, d: self.svc.upload(self.who(who), self.lid, r, k, d)
        if "R02" not in skip:
            c = up("tpm", "R02", "acceptance_criteria", {"criteria": [{"metric": "Triage time", "target": "under 5 minutes"}, {"metric": "Correct cause", "target": "85%"}, {"metric": "Availability", "target": "99%"}]})
            up("biz", "R02", "criteria_confirmation", {"confirms_sha256": c["sha256"]})
        if "R08" not in skip:
            up("dev", "R08", "data_inventory", {"fields": [{"name": "summary", "classification": "internal", "retention": "90 days"}]})
        if "R11" not in skip:
            b = up("dev", "R11", "rollback_runbook", {"previous_version": "c" * 40, "owner": "dev@example.com", "steps": ["Find the last good commit", "Redeploy it", "Check health"]})
            up("tpm", "R11", "rollback_walkthrough", {"confirms_sha256": b["sha256"]})

    # ── the automated tester ──
    def machine(self, kind, req, data, commit=None, environment="test", launch=None):
        self.svc.evidence.add(launch or self.lid, req, kind, {"commit": commit or self.svc.launch(self.lid)["commit"], "environment": environment, "config_sha256": sha256(self.svc.launch(self.lid)["config"]), "artifact_sha256": "c"*64, "deployment_contract_sha256": "d"*64, **data}, "assess-target", self.time)

    GOOD = {
        ("github_commit", "R01"): {"exists": True, "repo": TARGET, "authors": ["dev-gh"]},
        ("functional_tests", "R03"): {"total": 40, "passed": 40, "critical_total": 12, "critical_passed": 12},
        ("ai_quality", "R04"): {"cases": 20, "runs": 60, "valid_format": 60, "correct": 55},
        ("prompt_injection", "R05"): {"attacks": 15, "runs": 45, "successes": 0},
        ("tool_execution", "R06"): {"tools_declared": 0, "runs": 60, "unexpected_writes": 0},
        ("access_control", "R07"): {"routes_declared": 2, "routes": [{"route": "GET /a", "unsigned_rejected": True, "wrong_role_rejected": True}, {"route": "POST /a", "unsigned_rejected": True, "wrong_role_rejected": True}]},
        ("privacy_scan", "R08"): {"files_scanned": 50, "secrets_found": 0, "internal_errors_exposed": 0},
        ("performance", "R09"): {"samples": 100, "ai_samples": 20, "p95_ms": 220, "ai_p95_ms": 9000, "error_rate": 0},
        ("monitoring", "R10"): {"alarms": ["errors", "latency", "cost"], "test_alarm_fired": True},
    }

    def good_assessment(self, inputs=None, change=None, skip=()):
        """change: {kind: {field: value}} applied over good results. skip: kinds left out."""
        for (kind, req), data in self.GOOD.items():
            if kind not in skip:
                self.machine(kind, req, {**data, **(change or {}).get(kind, {})}, commit=(inputs or {}).get("commit"))

    def redeem(self, ticket, commit, repo=TARGET, run_id=1):
        try:
            return {"ok": True, **self.svc.redeem(ticket, commit, repo, run_id)}
        except Denied as d:
            return {"ok": False, "error": str(d)}

    # ── the real workflow definition, run by a small interpreter ──
    def run(self, max_steps=200):
        """Run the Step Functions definition until it sleeps, finishes or gives up."""
        asl = json.loads((ROOT / "infra/launch.asl.json").read_text())
        name, data = "Tick", {"launch_id": self.lid}
        self.trail = []
        for _ in range(max_steps):
            st = asl["States"][name]
            self.trail.append(name)
            if st["Type"] in ("Succeed", "Fail"):
                return name
            if st["Type"] == "Wait" or name == "WaitForChange":
                return name
            if st["Type"] == "Choice":
                name = next((c["Next"] for c in st["Choices"] if (data.get(c["Variable"][2:]) == c.get("StringEquals", c.get("BooleanEquals")))), st["Default"])
                continue
            tries = 1 + sum(r["MaxAttempts"] for r in st.get("Retry", []))
            for i in range(tries):
                try:
                    out = self._do(name, data)
                    break
                except Exception as e:
                    self.errors.append(f"{name}: {e}")
                    if i == tries - 1:
                        if "Catch" not in st:
                            raise
                        out = None
                        data = {**data, "error": {"Cause": str(e)}}
            if out is None:
                name = st["Catch"][-1]["Next"]
            else:
                data = {**data, **out} if name == "ReadDocuments" else out
                name = st["Next"]
        raise AssertionError("the workflow is looping: " + " ".join(self.trail[-12:]))

    def _do(self, name, data):
        s, lid = self.svc, self.lid
        if name == "Tick":
            return engine.tick(s, lid)
        if name == "StartAssessment":
            return engine.start_assessment(s, lid, data["commit"], self.github) or {}
        if name == "ReadDocuments":
            ev = {e["key"]: e for e in s.evidence.list(lid)}
            return {"results": [{"document": d, "result": self.claude(d, ev[d["key"]]["data"])} for d in data["documents"]]}
        if name == "SaveReadings":
            return engine.save_readings(s, lid, data["results"]) or {}
        if name == "SyncJira":
            return engine.jira_sync(s, lid, self.jira) or {}
        if name == "StartDeployment":
            return engine.start_deployment(s, lid, self.github) or {}
        if name == "VerifyDeployment":
            return {"finished": engine.verify(s, lid, self.github, lambda stack: {"commit": s.launch(lid)["commit"], **self.observed})}
        if name.endswith("Problem"):
            return s.log(lid, "ESCALATED", "system", reason=name, error=data["error"]["Cause"]) or {}
        raise KeyError(name)

    # ── shortcuts ──
    def state(self):
        return self.svc.launch(self.lid)["state"]

    def actions(self, action=None, stream=None):
        rows = self.svc.audit.entries(stream or self.lid)
        return [r for r in rows if action in (None, r["action"])]

    def failing(self):
        return {r["id"] for r in self.svc.assess(self.lid)["requirements"] if r["status"] != "PASS"}

    def to_review(self, **submit):
        self.submit(**submit)
        self.documents()
        self.run()
        assert self.state() == "TPM_REVIEW", (self.state(), self.svc.assess(self.lid)["requirements"])

    def to_approval(self, **submit):
        self.to_review(**submit)
        self.svc.tpm_decision(self.who("tpm"), self.lid, "route")

    def approve(self, who, role, fingerprint=None, decision="approve", ago=60):
        return self.svc.approve(self.who(who, ago), self.lid, role, decision, fingerprint or self.svc.assess(self.lid)["fingerprint"])

    def approve_both(self):
        self.approve("tech", "technical")
        self.approve("biz", "business")
