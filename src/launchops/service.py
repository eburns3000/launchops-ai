"""LaunchOps decisions. Every rule that protects a release is enforced here, on the server."""
import json
import os
import re
import secrets
from datetime import datetime, timedelta, timezone

from . import RULESET_VERSION
from .canonical import release_fingerprint, sha256
from .evidence import Evidence
from .rules import FAIL, PASS, REQUIREMENTS, SOURCES, evaluate
from .store import Audit, Conflict, Table

MOVES = {
    "COLLECTING": {"TPM_REVIEW", "ESCALATED", "REJECTED", "FAILED"},
    "ESCALATED": {"COLLECTING", "REJECTED"},
    "TPM_REVIEW": {"COLLECTING", "AWAITING_APPROVAL", "REJECTED"},
    "AWAITING_APPROVAL": {"COLLECTING", "AUTHORIZED", "TEST_COMPLETE", "REJECTED"},
    "AUTHORIZED": {"DEPLOYING", "FAILED"},
    "DEPLOYING": {"VERIFYING", "FAILED"},
    "VERIFYING": {"COMPLETE", "FAILED"},
}
OPEN_STATES = {"COLLECTING", "ESCALATED", "TPM_REVIEW", "AWAITING_APPROVAL"}
ATTENTION = {"ESCALATED", "SPEND_WARNING", "SPEND_BLOCKED", "DENIED", "VERIFICATION_FAILED", "SUSPENDED"}
STAFF = {"tpm", "technical_approver", "business_approver"}
APPROVAL_LIFE = timedelta(hours=24)
TICKET_LIFE = timedelta(minutes=15)
ASSESSMENT_CAP = 2_000_000  # millionths of a dollar: $2 for each version assessed
TOTAL_CAP = 25_000_000      # $25 for the build and test period
WARN_AT = {"SYSTEM": 0.8}      # warn at 80% of the total; one assessment normally sets aside most of its $2, so warn at 95%
DEFAULT_POLICY = {"roles": {"technical": "technical_approver", "business": "business_approver"}, "max_sign_in_age_seconds": 900}


class Denied(Exception):
    """The request is understood and refused. Every one of these is written to the audit log."""


class Service:
    def __init__(self, now=None):
        self._now = now
        self.state, self.approvals, self.tickets = Table("STATE_TABLE"), Table("APPROVALS_TABLE"), Table("TICKETS_TABLE")
        self.audit, self.evidence = Audit(), Evidence()
        self.policy = json.loads(os.environ.get("APPROVAL_POLICY") or "null") or DEFAULT_POLICY
        self.targets = json.loads(os.environ["TARGETS"])  # repo -> {"environment": ..., "stack": ...}
        if len(self.policy["roles"]) < 2:
            raise RuntimeError("at least two approval roles are required")

    def now(self):
        return self._now() if self._now else datetime.now(timezone.utc)

    # ── shared guards ────────────────────────────────────────────────────────
    def log(self, launch_id, action, actor, **detail):
        who = actor if isinstance(actor, str) else actor["email"]
        self.audit.append(launch_id, action, who, self.now(), detail)
        if action in ATTENTION:  # CloudWatch watches for this line and emails the owner
            print(json.dumps({"alert": "LAUNCHOPS_ATTENTION", "action": action, "launch": launch_id}))

    def deny(self, launch_id, actor, reason, **detail):
        self.log(launch_id, "DENIED", actor, reason=reason, **detail)
        raise Denied(reason)

    def suspended(self):
        s = self.state.get("SYSTEM", "SUSPENSION")
        return bool(s and s["active"])

    def guard_running(self, launch_id, actor):
        if self.suspended():
            self.deny(launch_id, actor, "LaunchOps is suspended")

    def launch(self, launch_id):
        x = self.state.get(f"LAUNCH#{launch_id}", "META")
        if not x:
            raise Denied("no such launch")
        return x

    def move(self, launch, to, actor, **changes):
        if to != launch["state"] and to not in MOVES.get(launch["state"], ()):
            raise Denied(f"cannot go from {launch['state']} to {to}")
        new = {**launch, **changes, "state": to, "version": launch["version"] + 1, "updated_at": self.now().isoformat()}
        self.state.replace(new, "version", launch["version"])
        self.log(launch["launch_id"], "STATE", actor, frm=launch["state"], to=to)
        return new

    # ── intake ───────────────────────────────────────────────────────────────
    def submit(self, actor, body, idempotency_key):
        if not STAFF & set(actor["groups"]):
            self.deny("SECURITY", actor, "not allowed to submit launches")
        self.guard_running("SECURITY", actor)
        get = lambda k: str(body.get(k) or "").strip()
        errors = [k for k in ("app", "repo", "commit", "technical_owner", "business_owner", "environment") if not get(k)]
        if errors:
            raise Denied("missing: " + ", ".join(errors))
        if not re.fullmatch(r"[0-9a-f]{40}", get("commit")):
            raise Denied("commit must be the full 40-character ID")
        target = self.targets.get(get("repo"))
        if not target or target["environment"] != get("environment"):
            raise Denied("this repository and environment are not an approved target")
        config = body.get("config", {})
        # Release 1 supports the audited preset only; arbitrary infrastructure overrides
        # must not bypass assessment, auth, credential isolation, or deployment boundaries.
        if config != {} or not isinstance(config, dict):
            raise Denied("config must be the audited empty preset; custom overrides are not supported")
        mode = body.get("policy_mode", "enforced")
        if mode not in ("enforced", "test"):
            raise Denied("policy_mode must be 'enforced' or 'test'")
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", idempotency_key or ""):
            raise Denied("an idempotency key is required")
        launch_id = "L" + sha256([actor["sub"], idempotency_key])[:12]
        launch = {"launch_id": launch_id, "app": get("app")[:80], "repo": get("repo"), "commit": get("commit"),
                  "environment": get("environment"), "config": config, "policy_mode": mode, "risk": "standard",
                  "technical_owner": get("technical_owner").lower(), "business_owner": get("business_owner").lower(),
                  "requested_by": actor["email"], "requester_sub": actor["sub"], "state": "COLLECTING", "version": 1,
                  "created_at": self.now().isoformat(), "updated_at": self.now().isoformat()}
        existing = self.state.get(f"LAUNCH#{launch_id}", "META")
        if existing:
            return existing, False
        try:  # one open launch per version, target and mode
            self.state.create("ACTIVE", self._lock(launch), {"launch_id": launch_id})
        except Conflict:
            raise Denied("a launch for this version is already open")
        self.state.create(f"LAUNCH#{launch_id}", "META", launch)
        self.state.put("LAUNCHES", f"{launch['created_at']}#{launch_id}", {"launch_id": launch_id})
        self.log(launch_id, "SUBMITTED", actor, commit=launch["commit"], mode=mode)
        return launch, True

    @staticmethod
    def _lock(l):
        return f"{l['repo']}#{l['commit']}#{l['environment']}#{l['policy_mode']}"

    def close(self, launch):
        self.state.t.delete_item(Key={"pk": "ACTIVE", "sk": self._lock(launch)})

    def change_release(self, actor, launch_id, commit):
        """A fix means a new commit. Old test evidence and approvals stop counting by themselves."""
        l = self.launch(launch_id)
        self.guard_running(launch_id, actor)
        if "tpm" not in actor["groups"]:
            self.deny(launch_id, actor, "only the TPM can change the release version")
        if l["state"] not in OPEN_STATES:
            self.deny(launch_id, actor, "this launch can no longer be changed")
        if not re.fullmatch(r"[0-9a-f]{40}", commit or "") or commit == l["commit"]:
            raise Denied("a different, full commit ID is required")
        new = {**l, "commit": commit}
        try:
            self.state.create("ACTIVE", self._lock(new), {"launch_id": launch_id})
        except Conflict:
            raise Denied("a launch for this version is already open")
        self.close(l)
        self.log(launch_id, "RELEASE_CHANGED", actor, frm=l["commit"], to=commit)
        return self.move(l, "COLLECTING", actor, commit=commit)

    # ── evidence and concerns ────────────────────────────────────────────────
    def upload(self, actor, launch_id, requirement, kind, data):
        l = self.launch(launch_id)
        self.guard_running(launch_id, actor)
        if not STAFF & set(actor["groups"]):
            self.deny(launch_id, actor, "not allowed to add evidence")
        if SOURCES.get(kind) == "machine":
            self.deny(launch_id, actor, f"{kind} is accepted only from the automated tester")
        if l["state"] not in OPEN_STATES:
            self.deny(launch_id, actor, "evidence is closed for this launch")
        try:
            e = self.evidence.add(launch_id, requirement, kind, data, actor["email"], self.now())
        except ValueError as x:
            raise Denied(str(x))
        self.log(launch_id, "EVIDENCE", actor, requirement=requirement, kind=kind, sha256=e["sha256"])
        if l["state"] != "COLLECTING":
            self.move(l, "COLLECTING", "system")
            if l["state"] != "ESCALATED":
                self.log(launch_id, "APPROVALS_VOIDED", "system", reason="evidence changed")
        return e

    def unread(self, launch_id, evidence):
        """Newest version of each uploaded document that Claude has not reviewed yet."""
        newest = {(e["requirement"], e["kind"]): e for e in evidence if e["source"] == "upload"}
        done = {r["sk"][5:] for r in self.state.query(f"LAUNCH#{launch_id}", "READ#") if r["ok"]}
        return [e for e in newest.values() if e["sha256"] not in done]

    def save_reading(self, launch_id, evidence_item, result):
        """Store what Claude reported. The only effect it can have is to add concerns."""
        pk, sha = f"LAUNCH#{launch_id}", evidence_item["sha256"]
        self.state.put(pk, f"READ#{sha}", {"ok": bool(result.get("ok")), "error": result.get("error", "")})
        for c in result.get("concerns", []) if result.get("ok") else []:
            cid = sha256([sha, c["type"], c["message"]])[:16]
            try:
                self.state.create(pk, f"CONCERN#{cid}", {"concern_id": cid, "requirement": evidence_item["requirement"], "evidence": sha,
                                                        "type": c["type"], "message": c["message"], "quote": c["quote"], "quote_found": c["quote_found"], "status": "open"})
            except Conflict:
                pass
        self.log(launch_id, "AI_READ", "claude", evidence=sha, ok=bool(result.get("ok")), concerns=len(result.get("concerns", [])))

    def concerns(self, launch_id, evidence):
        """Open concerns about current evidence, plus one for every document nobody has reviewed."""
        newest = {(e["requirement"], e["kind"]): e["sha256"] for e in evidence}
        live = set(newest.values())
        rows = self.state.query(f"LAUNCH#{launch_id}", "CONCERN#")
        out = [c for c in rows if c["status"] == "open" and c["evidence"] in live]
        closed = {c["evidence"] for c in rows if c["type"] == "unread" and c["status"] != "open"}
        out += [{"concern_id": "unread-" + e["sha256"][:12], "requirement": e["requirement"], "evidence": e["sha256"], "type": "unread", "status": "open",
                 "message": f"{e['kind']} has not been reviewed yet", "quote": "", "quote_found": False}
                for e in self.unread(launch_id, evidence) if e["sha256"] not in closed]
        return out

    def dismiss(self, actor, launch_id, concern_id, reason):
        l = self.launch(launch_id)
        self.guard_running(launch_id, actor)
        if "tpm" not in actor["groups"]:
            self.deny(launch_id, actor, "only the TPM can close a concern")
        if len((reason or "").strip()) < 10:
            raise Denied("give a reason of at least 10 characters")
        c = next((c for c in self.concerns(launch_id, self.evidence.list(launch_id)) if c["concern_id"] == concern_id), None)
        if not c:
            raise Denied("no such open concern")
        if l["state"] not in OPEN_STATES:
            self.deny(launch_id, actor, "this launch can no longer be changed")
        c = {k: v for k, v in c.items() if k not in ("pk", "sk")}
        self.state.put(f"LAUNCH#{launch_id}", f"CONCERN#{concern_id}", {**c, "status": "closed", "closed_by": actor["email"], "reason": reason.strip()})
        self.log(launch_id, "CONCERN_CLOSED", actor, concern=concern_id, reason=reason.strip())

    # ── assessment ───────────────────────────────────────────────────────────
    def assess(self, launch_id):
        l = self.launch(launch_id)
        ev = self.evidence.list(launch_id)
        concerns = self.concerns(launch_id, ev)
        results = []
        for r in REQUIREMENTS:
            status, reasons = evaluate(r["id"], l, ev, self.now(), concerns)
            results.append({"id": r["id"], "name": r["name"], "owner": l[r["owner"] + "_owner"], "status": status, "reasons": reasons})
        # All currently selected machine evidence must describe one assessed artifact.
        current = {}
        for e in ev:
            if e["source"] == "machine" and e["data"].get("commit") == l["commit"]:
                current[e["kind"]] = e
        hashes = {(e["data"].get("artifact_sha256"), e["data"].get("deployment_contract_sha256")) for e in current.values()}
        artifact, contract = next(iter(hashes)) if len(hashes) == 1 else (None,None)
        if current and not (artifact and contract):
            for r in results:
                if any(SOURCES[k] == "machine" for spec in REQUIREMENTS if spec["id"] == r["id"] for k in spec["kinds"]):
                    r["status"] = FAIL
                    r["reasons"].append("machine evidence does not identify one common artifact")
        return {"launch": l, "requirements": results, "concerns": concerns, "artifact_sha256": artifact, "deployment_contract_sha256": contract, "ready": all(r["status"] == PASS for r in results),
                "fingerprint": release_fingerprint(l, ev, RULESET_VERSION), "evidence": ev}

    def tpm_decision(self, actor, launch_id, decision, note=""):
        l = self.launch(launch_id)
        self.guard_running(launch_id, actor)
        if "tpm" not in actor["groups"]:
            self.deny(launch_id, actor, "only the TPM can make this decision")
        if decision == "reject":
            self.close(l)
            return self.move(l, "REJECTED", actor)
        if decision == "return":
            self.log(launch_id, "RETURNED", actor, note=note[:500])
            return self.move(l, "COLLECTING", actor)
        if decision != "route":
            raise Denied("decision must be route, return or reject")
        a = self.assess(launch_id)
        if l["state"] != "TPM_REVIEW" or not a["ready"]:
            self.deny(launch_id, actor, "not every requirement passes, so this cannot go to approvers")
        return self.move(l, "AWAITING_APPROVAL", actor, reviewer_sub=actor["sub"], reviewed_fingerprint=a["fingerprint"], round=l.get("round", 0) + 1)

    # ── approval ─────────────────────────────────────────────────────────────
    def independence_problems(self, actor, role, launch, evidence):
        p = []
        if actor["sub"] == launch["requester_sub"]:
            p.append("the requester cannot approve")
        if actor["sub"] == launch.get("reviewer_sub"):
            p.append("the TPM reviewer cannot approve")
        if any(e["submitted_by"] == actor["email"] and not (role == "business" and e["kind"] == "criteria_confirmation") for e in evidence):
            p.append("someone who supplied evidence cannot approve it")
        authors = {a.lower() for e in evidence if e["kind"] == "github_commit" and e["data"].get("commit") == launch["commit"] for a in e["data"].get("authors") or []}
        if not authors or any(a == "unknown" or a.startswith("unknown:") for a in authors):
            p.append("the code authors are unknown")
        if not actor.get("github") or actor["github"].lower() in ("none", "unknown"):
            p.append("the approver's GitHub identity is not on record")
        elif actor["github"].lower() in authors:
            p.append("a code author cannot approve")
        return p

    def approve(self, actor, launch_id, role, decision, fingerprint):
        l = self.launch(launch_id)
        self.guard_running(launch_id, actor)
        group = self.policy["roles"].get(role)
        if not group or group not in actor["groups"]:
            self.deny(launch_id, actor, f"not authorized to approve as {role}")
        if decision not in ("approve", "reject"):
            raise Denied("decision must be approve or reject")
        if l["state"] != "AWAITING_APPROVAL":
            self.deny(launch_id, actor, "this launch is not waiting for approval")
        if not 0 <= self.now().timestamp() - actor["auth_time"] <= self.policy["max_sign_in_age_seconds"]:
            self.deny(launch_id, actor, "sign in again before approving")
        a = self.assess(launch_id)
        if fingerprint != a["fingerprint"] or l.get("reviewed_fingerprint") != a["fingerprint"]:
            self.deny(launch_id, actor, "the release changed after you opened it")
        if not a["ready"]:
            self.deny(launch_id, actor, "a requirement no longer passes")
        problems = self.independence_problems(actor, role, l, a["evidence"])
        others = [x for x in self.approvals.query(launch_id, self._round(l, fingerprint)) if x["sub"] == actor["sub"] and x["role"] != role]
        if others:
            problems.append("one person cannot fill two approval roles")
        if problems and l["policy_mode"] == "enforced":
            self.deny(launch_id, actor, "; ".join(problems))
        try:
            self.approvals.create(launch_id, self._round(l, fingerprint) + role, {"role": role, "decision": decision, "sub": actor["sub"], "email": actor["email"],
                                  "at": self.now().isoformat(), "fingerprint": fingerprint, "policy_mode": l["policy_mode"], "independence_problems": problems})
        except Conflict:
            self.deny(launch_id, actor, f"the {role} decision has already been recorded")
        self.log(launch_id, "APPROVAL", actor, role=role, decision=decision, fingerprint=fingerprint, mode=l["policy_mode"])

    @staticmethod
    def _round(launch, fingerprint):
        """Approvals belong to one version AND one trip through TPM review."""
        return f"{fingerprint}#{launch.get('round', 0)}#"

    def approval_status(self, launch, fingerprint):
        rows = {x["role"]: x for x in self.approvals.query(launch["launch_id"], self._round(launch, fingerprint))}
        if any(x["decision"] == "reject" for x in rows.values()):
            return "rejected", rows
        fresh = all(self.now() - datetime.fromisoformat(x["at"]) <= APPROVAL_LIFE for x in rows.values())
        if rows and not fresh:
            return "expired", rows
        complete = set(self.policy["roles"]) <= set(rows) and fresh
        return ("approved" if complete else "waiting"), rows

    def _authorized(self, launch_id):
        """The full release test, run again from stored records at each step that matters."""
        a = self.assess(launch_id)
        status, rows = self.approval_status(a["launch"], a["fingerprint"])
        why = []
        if self.suspended():
            why.append("LaunchOps is suspended")
        if not self.audit.verify(launch_id)[0]:
            why.append("audit integrity check failed")
        if not a.get("artifact_sha256"):
            why.append("no verified artifact digest")
        if os.environ.get("RELEASE_ENABLED", "false").lower() != "true":
            why.append("release deployment is disabled until the isolated integration acceptance gate is approved")
        if a["launch"]["policy_mode"] != "enforced":
            why.append("test-mode approvals can never release")
        if not a["ready"]:
            why.append("a requirement does not pass")
        if a["launch"].get("reviewed_fingerprint") != a["fingerprint"]:
            why.append("the release changed after TPM review")
        if status != "approved":
            why.append("both approvals are not in place")
        if len({x["sub"] for x in rows.values()}) < len(self.policy["roles"]):
            why.append("approvals must come from different people")
        if any(x["independence_problems"] or x["policy_mode"] != "enforced" for x in rows.values()):
            why.append("an approval was not independent")
        return a, why

    # ── release ──────────────────────────────────────────────────────────────
    def issue_ticket(self, launch_id):
        a, why = self._authorized(launch_id)
        l = a["launch"]
        if l["state"] != "AWAITING_APPROVAL":
            why.append("the launch is not at the approval step")
        if why:
            self.deny(launch_id, "system", "; ".join(why))
        ticket = secrets.token_hex(16)
        try:  # only ever one ticket for one approved release
            self.tickets.create(launch_id, self._round(l, a["fingerprint"]), {"ticket": ticket})
        except Conflict:
            self.deny(launch_id, "system", "a ticket was already issued for this release")
        self.tickets.create(f"TICKET#{ticket}", "T", {"launch_id": launch_id, "fingerprint": a["fingerprint"], "commit": l["commit"], "used": False,
                            "expires_at": (self.now() + TICKET_LIFE).isoformat()})
        self.move(l, "AUTHORIZED", "system")
        self.log(launch_id, "TICKET_ISSUED", "system", ticket=ticket[:6] + "...", fingerprint=a["fingerprint"])
        return ticket

    def redeem(self, ticket, commit, repo, run_id):
        """Called by the deployment workflow. Works once, for one commit, for 15 minutes."""
        t = self.tickets.get(f"TICKET#{ticket}", "T") if re.fullmatch(r"[0-9a-f]{32}", ticket or "") else None
        who = f"github-run-{run_id}"
        if not t:
            self.deny("SECURITY", who, "unknown release ticket")
        lid = t["launch_id"]
        a, why = self._authorized(lid)
        if a["launch"]["state"] != "AUTHORIZED":
            why.append("the launch is not authorized")
        if t["used"]:
            why.append("this ticket was already used")
        if self.now() > datetime.fromisoformat(t["expires_at"]):
            why.append("this ticket has expired")
        if commit != t["commit"] or commit != a["launch"]["commit"] or repo != a["launch"]["repo"]:
            why.append("the code being deployed is not the approved code")
        if t["fingerprint"] != a["fingerprint"]:
            why.append("the release changed after the ticket was issued")
        if why:
            self.deny(lid, who, "; ".join(why))
        try:
            self.tickets.replace({**t, "used": True, "run_id": str(run_id), "used_at": self.now().isoformat()}, "used", False)
        except Conflict:
            self.deny(lid, who, "this ticket was already used")
        self.log(lid, "TICKET_REDEEMED", who, commit=commit)
        intact, head = self.audit.verify(lid)
        return {"launch_id": lid, "config": a["launch"]["config"], "artifact_sha256": a["artifact_sha256"], "deployment_contract_sha256": a["deployment_contract_sha256"], "stack": self.targets[repo]["stack"], "audit_head": head, "audit_intact": intact}

    def verify_deployment(self, launch_id, observed):
        """Compare what is running with what was approved. Unknown counts as failed."""
        l = self.launch(launch_id)
        checks = {"workflow_succeeded": observed.get("workflow") == "success", "audit_intact": self.audit.verify(launch_id)[0], "commit_matches": observed.get("commit") == l["commit"],
                  "rejects_unsigned": observed.get("unsigned_status") in (401, 403), "healthy": observed.get("health_status") == 200}
        ok = all(checks.values())
        self.state.put(f"LAUNCH#{launch_id}", "DEPLOYMENT", {"observed": observed, "checks": checks, "ok": ok, "at": self.now().isoformat()})
        self.log(launch_id, "VERIFIED" if ok else "VERIFICATION_FAILED", "system", **checks)
        self.close(l)
        return self.move(l, "COMPLETE" if ok else "FAILED", "system")

    # ── suspension, spending, time ───────────────────────────────────────────
    def suspend(self, actor, reason):
        if not STAFF & set(actor["groups"]):
            self.deny("SECURITY", actor, "not allowed to suspend")
        self.state.put("SYSTEM", "SUSPENSION", {"active": True, "by": actor["email"], "reason": (reason or "")[:300], "at": self.now().isoformat()})
        self.log("SYSTEM", "SUSPENDED", actor, reason=(reason or "")[:300])

    def resume(self, actor, reason):
        if "tpm" not in actor["groups"]:
            self.deny("SYSTEM", actor, "only the TPM can resume")
        self.state.put("SYSTEM", "SUSPENSION", {"active": False, "by": actor["email"], "reason": (reason or "")[:300], "at": self.now().isoformat()})
        self.log("SYSTEM", "RESUMED", actor, reason=(reason or "")[:300])

    def reserve_spend(self, launch_id, commit, micros, what, reservation_id=None):
        """Atomically reserve both caps. A retry of the same reservation is harmless."""
        import boto3
        from botocore.exceptions import ClientError
        if type(micros) is not int or not 0 < micros <= min(ASSESSMENT_CAP, TOTAL_CAP):
            self.log(launch_id, "SPEND_BLOCKED", "system", what=what, reason="invalid or oversized reservation")
            return False
        pk = f"LAUNCH#{launch_id}"
        rid = reservation_id or secrets.token_hex(16)
        sk = f"RESERVATION#{commit}#{rid}"
        existing = self.state.get(pk, sk)
        if existing:
            return existing["reserved"] == micros and not existing.get("settled")
        table = self.state.t.name
        key = lambda p, s: {"pk": {"S": p}, "sk": {"S": s}}
        pairs = [(pk, f"SPEND#{commit}", ASSESSMENT_CAP), ("SYSTEM", "SPEND", TOTAL_CAP)]
        operations = [{"Update": {"TableName": table, "Key": key(p, s), "UpdateExpression": "ADD micros :m",
            "ConditionExpression": "attribute_not_exists(micros) OR micros <= :room",
            "ExpressionAttributeValues": {":m": {"N": str(micros)}, ":room": {"N": str(cap-micros)}}}} for p,s,cap in pairs]
        operations.append({"Put": {"TableName": table, "Item": {**key(pk,sk), "reserved": {"N": str(micros)}, "settled": {"BOOL": False}},
                                   "ConditionExpression": "attribute_not_exists(pk)"}})
        try:
            boto3.client("dynamodb").transact_write_items(TransactItems=operations)
        except ClientError as e:
            if e.response["Error"]["Code"] != "TransactionCanceledException":
                raise
            previous = self.state.get(pk, sk)
            if previous:
                return previous["reserved"] == micros and not previous.get("settled")
            self.log(launch_id, "SPEND_BLOCKED", "system", what=what)
            return False
        for p,s,cap in pairs:
            total = self.state.get(p,s)["micros"]
            if total >= cap * WARN_AT.get(p, 0.95) > total - micros:
                self.log(launch_id, "SPEND_WARNING", "system", scope="total" if p=="SYSTEM" else "assessment", used_usd=total/1e6, limit_usd=cap/1e6)
        return True

    def settle_spend(self, launch_id, commit, reserved, actual, reservation_id):
        """Exactly-once settlement, preserving truthful actual spend even on overrun."""
        import boto3
        from botocore.exceptions import ClientError
        if type(actual) is not int or actual < 0:
            actual = reserved   # unknown cost: keep the full reservation
        pk, sk = f"LAUNCH#{launch_id}", f"RESERVATION#{commit}#{reservation_id}"
        row = self.state.get(pk, sk)
        if not row or row["reserved"] != reserved:
            raise ValueError("settlement has no matching reservation")
        if row.get("settled"):
            return False
        table = self.state.t.name
        key = lambda p,s: {"pk": {"S": p}, "sk": {"S": s}}
        ops = [{"Update": {"TableName": table, "Key": key(pk,sk), "UpdateExpression": "SET settled = :yes, actual = :actual",
                           "ConditionExpression": "settled = :no AND reserved = :reserved",
                           "ExpressionAttributeValues": {":yes":{"BOOL":True},":no":{"BOOL":False},":actual":{"N":str(actual)},":reserved":{"N":str(reserved)}}}}]
        for p,s in ((pk,f"SPEND#{commit}"),("SYSTEM","SPEND")):
            ops.append({"Update": {"TableName": table, "Key": key(p,s), "UpdateExpression": "ADD micros :delta",
                                   "ConditionExpression": "micros >= :reserved",
                                   "ExpressionAttributeValues": {":delta":{"N":str(actual-reserved)},":reserved":{"N":str(reserved)}}}})
        try:
            boto3.client("dynamodb").transact_write_items(TransactItems=ops)
        except ClientError as e:
            if e.response["Error"]["Code"] == "TransactionCanceledException" and (self.state.get(pk,sk) or {}).get("settled"):
                return False
            raise
        self.log(launch_id, "SPEND", "system", usd=actual/1e6, reservation=reservation_id)
        if actual > reserved:
            self.state.put("SYSTEM","SUSPENSION",{"active":True,"by":"system","reason":"provider cost exceeded reservation","at":self.now().isoformat()})
            self.log(launch_id,"SPEND_BLOCKED","system",reason="provider overrun; suspended before further requests")
        return True

    def record_time(self, actor, launch_id, seconds, activity, method):
        if method not in ("manual", "launchops") or not isinstance(seconds, int) or not 0 < seconds <= 14400:
            raise Denied("time must be 1 to 14400 seconds, and the method manual or launchops")
        self.log(launch_id, "HUMAN_TIME", actor, seconds=seconds, activity=str(activity)[:80], method=method)
