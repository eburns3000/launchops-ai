"""The workflow brain. Step Functions calls tick(); it looks at stored facts and names the next step."""
from datetime import datetime, timedelta

from . import reader
from .canonical import sha256
from .rules import BY_ID, FAIL, MISSING, PASS, SOURCES
from .store import Conflict
from .service import Denied

TERMINAL = {"COMPLETE", "FAILED", "REJECTED", "TEST_COMPLETE"}
FOLLOW_UP_EVERY = timedelta(days=1)
MAX_FOLLOW_UPS = 3
DUE = timedelta(days=5)
ASSESSMENT_BUDGET = 1_500_000  # $1.50 of Claude calls for one test run; the tester stops at this figure


def tick(svc, launch_id):
    l = svc.launch(launch_id)
    pk = f"LAUNCH#{launch_id}"
    if l["state"] in TERMINAL:
        return {"next": "DONE", "state": l["state"]}
    if svc.suspended():
        return {"next": "WAIT", "seconds": 900}
    if l["state"] == "COLLECTING":
        if not svc.state.get(pk, f"ASSESS#{l['commit']}"):
            return {"next": "ASSESS", "commit": l["commit"]}
        settle_assessment(svc, launch_id, l["commit"])
        docs = plan_reading(svc, launch_id)
        if docs:
            return {"next": "READ", "documents": docs}
        a = svc.assess(launch_id)
        if jira_plan(svc, a):
            return {"next": "SYNC"}
        if a["ready"]:
            svc.move(l, "TPM_REVIEW", "system")
            return {"next": "WAIT", "seconds": 86400}
        return {"next": "WAIT", "seconds": 300}
    if l["state"] == "TPM_REVIEW":
        if not svc.assess(launch_id)["ready"]:
            svc.move(l, "COLLECTING", "system")
            return {"next": "TICK"}
        return {"next": "WAIT", "seconds": 86400}
    if l["state"] == "AWAITING_APPROVAL":
        a = svc.assess(launch_id)
        status, _ = svc.approval_status(l, a["fingerprint"])
        if a["fingerprint"] != l["reviewed_fingerprint"] or not a["ready"] or status in ("rejected", "expired"):
            svc.log(launch_id, "APPROVALS_VOIDED", "system", reason="rejected by an approver" if status == "rejected" else "approvals expired" if status == "expired" else "the release or its evidence changed")
            svc.move(l, "COLLECTING", "system")
            return {"next": "TICK"}
        if status == "approved":
            if l["policy_mode"] == "test":
                svc.close(l)
                svc.move(l, "TEST_COMPLETE", "system")
                return {"next": "DONE", "state": "TEST_COMPLETE"}
            try:
                svc.issue_ticket(launch_id)
            except Denied:
                # No ticket, no deployment. Approval is held until policy or evidence changes.
                return {"next": "WAIT", "seconds": 900}
            return {"next": "DEPLOY"}
        return {"next": "WAIT", "seconds": 3600}
    if l["state"] == "ESCALATED":
        if svc.assess(launch_id)["ready"]:
            svc.move(l, "COLLECTING", "system")
            return {"next": "TICK"}
        return {"next": "WAIT", "seconds": 3600}
    t = ticket_for(svc, l)
    if l["state"] == "AUTHORIZED":
        if t["used"]:
            svc.move(l, "DEPLOYING", "system", run_id=t["run_id"])
            return {"next": "WAIT", "seconds": 60}
        if svc.now() > datetime.fromisoformat(t["expires_at"]):
            svc.close(l)
            svc.log(launch_id, "ESCALATED", "system", reason="the release ticket expired before deployment started")
            svc.move(l, "FAILED", "system")
            return {"next": "DONE", "state": "FAILED"}
        return {"next": "WAIT", "seconds": 60} if svc.state.get(pk, "DISPATCH#deploy") else {"next": "DEPLOY"}
    return {"next": "VERIFY"}  # DEPLOYING or VERIFYING


def ticket_for(svc, launch):
    ref = svc.tickets.get(launch["launch_id"], svc._round(launch, launch["reviewed_fingerprint"]))
    return {**svc.tickets.get(f"TICKET#{ref['ticket']}", "T"), "ticket": ref["ticket"]}


# ── reading documents ────────────────────────────────────────────────────────
def plan_reading(svc, launch_id):
    """Documents Claude has not tried yet, each with its worst-case cost already set aside."""
    out, commit = [], svc.launch(launch_id)["commit"]
    for e in svc.unread(launch_id, svc.evidence.list(launch_id)):
        if svc.state.get(f"LAUNCH#{launch_id}", f"READ#{e['sha256']}"):
            continue  # tried and failed: a person must review it
        micros = reader.worst_case(str(e["data"]))
        if not svc.reserve_spend(launch_id, commit, micros, f"reading {e['kind']}", reservation_id="read-"+e["sha256"]):
            svc.save_reading(launch_id, e, {"ok": False, "error": "spending limit reached"})
            continue
        out.append({"launch_id": launch_id, "key": e["key"], "sha256": e["sha256"], "requirement": e["requirement"], "kind": e["kind"], "commit": commit, "reserved": micros, "reservation_id": "read-"+e["sha256"]})
    return out


def save_readings(svc, launch_id, results):
    ev = {e["sha256"]: e for e in svc.evidence.list(launch_id)}
    for r in results:
        svc.settle_spend(launch_id, r["document"]["commit"], r["document"]["reserved"], r["result"].get("micros", r["document"]["reserved"]), r["document"]["reservation_id"])
        svc.save_reading(launch_id, ev[r["document"]["sha256"]], r["result"])


# ── Jira: tasks, defects, follow-ups ─────────────────────────────────────────
def jira_plan(svc, a):
    """What Jira still needs, worked out from stored facts, so repeating it is harmless."""
    lid, commit = a["launch"]["launch_id"], a["launch"]["commit"]
    pk = f"LAUNCH#{lid}"
    issues = {i["sk"][5:]: i for i in svc.state.query(pk, "JIRA#")}
    plan = []
    for r in a["requirements"]:
        if r["id"] not in issues or "key" not in issues[r["id"]]:
            plan.append({"do": "task", "id": r["id"], "req": r})
        defect = f"{r['id']}-{sha256([commit, r['reasons']])[:8]}"
        machine_ran = r["status"] == FAIL and any(SOURCES[k] == "machine" for k in BY_ID[r["id"]]["kinds"])
        if machine_ran and ("key" not in issues.get(defect, {})):
            plan.append({"do": "defect", "id": defect, "req": r})
        f = svc.state.get(pk, f"FOLLOW#{r['id']}") or {"count": 0, "last": a["launch"]["created_at"]}
        if r["status"] == MISSING and svc.now() - datetime.fromisoformat(f["last"]) >= FOLLOW_UP_EVERY:
            plan.append({"do": "follow" if f["count"] < MAX_FOLLOW_UPS else "escalate", "id": r["id"], "req": r, "count": f["count"]})
    passed = {r["id"] for r in a["requirements"] if r["status"] == PASS}
    plan += [{"do": "verified", "id": i["sk"][5:], "issue": i} for i in issues.values()
             if i["type"] == "defect" and i["requirement"] in passed and "key" in i and not i.get("verified")]
    return plan


def jira_sync(svc, launch_id, jira):
    svc.guard_running(launch_id, "system")
    a = svc.assess(launch_id)
    pk = f"LAUNCH#{launch_id}"
    due = (svc.now() + DUE).date().isoformat()
    for p in jira_plan(svc, a):
        if p["do"] == "verified":  # fixed means the retest passed, whatever the Jira status says
            i = p["issue"]
            jira.comment(i["key"], f"Retest passed on version {a['launch']['commit'][:8]}.")
            svc.state.put(pk, i["sk"], {**{k: v for k, v in i.items() if k not in ("pk", "sk")}, "verified": True})
            svc.log(launch_id, "DEFECT_VERIFIED", "system", key=i["key"], requirement=i["requirement"])
            continue
        r = p["req"]
        if p["do"] in ("task", "defect"):
            label = f"launchops-{launch_id}-{p['id']}"
            try:  # claim it first; if a retry finds the claim, look in Jira before creating anything
                svc.state.create(pk, f"JIRA#{p['id']}", {"type": p["do"], "requirement": r["id"]})
            except Conflict:
                pass
            key, assigned = jira.find(label), True
            if not key:
                text = f"Launch {launch_id}, version {a['launch']['commit'][:8]}. Owner: {r['owner']}.\n" + ("Failed: " if p["do"] == "defect" else "Needed: ") + ("; ".join(r["reasons"]) or r["name"])
                key, assigned = jira.create(f"[{r['id']}] {'Fix' if p['do'] == 'defect' else 'Provide'}: {r['name']}", text, label, r["owner"], due, p["do"] == "defect")
            svc.state.put(pk, f"JIRA#{p['id']}", {"type": p["do"], "requirement": r["id"], "key": key, "assigned": assigned, "commit": a["launch"]["commit"], "at": svc.now().isoformat()})
            svc.log(launch_id, "JIRA_DEFECT" if p["do"] == "defect" else "JIRA_TASK", "system", key=key, requirement=r["id"], assigned=assigned)
        elif p["do"] == "follow":
            svc.state.put(pk, f"FOLLOW#{r['id']}", {"count": p["count"] + 1, "last": svc.now().isoformat()})
            key = svc.state.get(pk, f"JIRA#{r['id']}")["key"]
            jira.comment(key, f"Reminder {p['count'] + 1} of {MAX_FOLLOW_UPS} for {r['owner']}: {'; '.join(r['reasons'])}")
            svc.log(launch_id, "FOLLOW_UP", "system", key=key, requirement=r["id"], number=p["count"] + 1)
        elif svc.launch(launch_id)["state"] == "COLLECTING":
            svc.log(launch_id, "ESCALATED", "system", requirement=r["id"], reason="no response after 3 reminders")
            svc.move(svc.launch(launch_id), "ESCALATED", "system")


# ── GitHub: assessment, deployment, verification ─────────────────────────────
def start_assessment(svc, launch_id, commit, github):
    svc.guard_running(launch_id, "system")
    l = svc.launch(launch_id)
    pk = f"LAUNCH#{launch_id}"
    if not svc.state.get(pk, f"BUDGET#{commit}"):  # reserve once, even if this step is retried
        svc.state.put(pk, f"BUDGET#{commit}", {"allowed": svc.reserve_spend(launch_id, commit, ASSESSMENT_BUDGET, "testing the application", reservation_id="assessment")})
    if not svc.state.get(pk, f"BUDGET#{commit}")["allowed"]:
        svc.state.put(f"LAUNCH#{launch_id}", f"ASSESS#{commit}", {"at": svc.now().isoformat(), "blocked": True})
        svc.log(launch_id, "ESCALATED", "system", reason="testing would go over the spending limit")
        return
    github.dispatch("assess-target.yml", f"{launch_id} {commit[:12]}", {"launch_id": launch_id, "repo": l["repo"], "commit": commit})
    svc.state.put(f"LAUNCH#{launch_id}", f"ASSESS#{commit}", {"at": svc.now().isoformat()})
    svc.log(launch_id, "ASSESSMENT_STARTED", "system", commit=commit)


def settle_assessment(svc, launch_id, commit):
    """Replace the amount set aside for testing with what the tester says it used."""
    pk = f"LAUNCH#{launch_id}"
    b = svc.state.get(pk, f"BUDGET#{commit}")
    if not b or not b["allowed"] or b.get("settled"):
        return
    used = next((e["data"].get("tokens") for e in svc.evidence.list(launch_id) if e["kind"] == "prompt_injection" and e["source"] == "machine" and e["data"].get("commit") == commit), None)
    if isinstance(used, dict) and all(isinstance(used.get(k), int) and used[k] >= 0 for k in ("input", "output")):
        svc.settle_spend(launch_id, commit, ASSESSMENT_BUDGET, used["input"] * reader.PRICE_IN + used["output"] * reader.PRICE_OUT, "assessment")
        svc.state.put(pk, f"BUDGET#{commit}", {"allowed": True, "settled": True})


def start_deployment(svc, launch_id, github):
    svc.guard_running(launch_id, "system")
    l = svc.launch(launch_id)
    t = ticket_for(svc, l)
    github.dispatch("release-target.yml", f"{launch_id} {l['commit'][:12]}", {"launch_id": launch_id, "repo": l["repo"], "commit": l["commit"]})
    svc.state.put(f"LAUNCH#{launch_id}", "DISPATCH#deploy", {"at": svc.now().isoformat()})
    svc.log(launch_id, "DEPLOYMENT_REQUESTED", "system", commit=l["commit"])


def verify(svc, launch_id, github, observe):
    """observe(stack) reads the running application itself; the workflow's own word is not enough."""
    l = svc.launch(launch_id)
    run = github.run(l["run_id"])
    if run["status"] != "completed":
        return False
    if l["state"] == "DEPLOYING":
        l = svc.move(l, "VERIFYING", "system")
    seen = observe(svc.targets[l["repo"]]["stack"]) if run["conclusion"] == "success" else {}
    svc.verify_deployment(launch_id, {**seen, "workflow": run["conclusion"]})
    return True
