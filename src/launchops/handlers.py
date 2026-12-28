"""Lambda entry points. Each runs under its own IAM role; see infra/template.yaml."""
import json
import os
import re
import urllib.error
import urllib.request

import boto3

from . import engine, reader, scenarios
from .clients import GitHub, Jira
from .metrics import measure
from .rules import REQUIREMENTS
from .service import Denied, Service
from .store import Conflict

_secrets = {}


def secret(name):
    if name not in _secrets:
        v = boto3.client("secretsmanager").get_secret_value(SecretId=os.environ[name])["SecretString"]
        _secrets[name] = json.loads(v)
    return _secrets[name]


def reply(code, body):
    return {"statusCode": code, "headers": {"content-type": "application/json", "cache-control": "no-store"}, "body": json.dumps(body, default=str)}


def actor_from(event):
    """Identity comes only from the token API Gateway has already verified."""
    c = event["requestContext"]["authorizer"]["jwt"]["claims"]
    if c.get("token_use") != "id" or not c.get("email") or str(c.get("email_verified")).lower() != "true":
        raise Denied("a verified sign-in is required")
    groups = c.get("cognito:groups") or ""
    groups = groups if isinstance(groups, list) else re.findall(r"[\w-]+", str(groups))
    return {"sub": c["sub"], "email": c["email"].lower(), "groups": groups, "auth_time": int(c["auth_time"]), "github": c.get("custom:github_login", "")}


def web(fn):
    def handler(event, _ctx=None):
        try:
            body = json.loads(event.get("body") or "{}")
            if not isinstance(body, dict):
                raise ValueError
            return reply(200, fn(Service(), actor_from(event), event.get("pathParameters") or {}, body, event))
        except Denied as d:
            return reply(403, {"error": str(d)})
        except Conflict:
            return reply(409, {"error": "someone else changed this at the same moment; reload and try again"})
        except (ValueError, KeyError):
            return reply(400, {"error": "the request is not valid"})
        except Exception as e:
            print(json.dumps({"level": "ERROR", "type": type(e).__name__, "message": str(e)}))
            return reply(500, {"error": "something went wrong; nothing was approved or released"})
    return handler


def wake(svc, launch_id):
    """Tell the waiting workflow to look again. If this fails, its own timer does it."""
    w = svc.state.get(f"LAUNCH#{launch_id}", "WAIT")
    if w:
        try:
            boto3.client("stepfunctions").send_task_success(taskToken=w["token"], output="{}")
        except Exception as e:
            print(json.dumps({"level": "INFO", "wake": type(e).__name__}))


def view(svc, launch_id):
    a = svc.assess(launch_id)
    pk = f"LAUNCH#{launch_id}"
    status, rows = svc.approval_status(a["launch"], a["fingerprint"])
    intact, head = svc.audit.verify(launch_id)
    spend = svc.state.get(pk, f"SPEND#{a['launch']['commit']}") or {}
    a["launch"].pop("requester_sub", None), a["launch"].pop("reviewer_sub", None)
    return {**a, "approvals": {"status": status, "roles": list(svc.policy["roles"]), "decisions": [{k: x[k] for k in ("role", "decision", "email", "at", "policy_mode", "independence_problems")} for x in rows.values()]},
            "closed_concerns": [c for c in svc.state.query(pk, "CONCERN#") if c["status"] != "open"],
            "jira": svc.state.query(pk, "JIRA#"), "deployment": svc.state.get(pk, "DEPLOYMENT"), "audit": svc.audit.entries(launch_id),
            "metrics": measure(svc.audit.entries(launch_id)), "audit_intact": intact, "audit_head": head, "spend_usd": int(spend.get("micros", 0)) / 1e6, "suspended": svc.suspended()}


@web
def api(svc, actor, path, body, event):
    route, lid = event["routeKey"], path.get("id")
    if route == "GET /launches":
        if not {"tpm", "technical_approver", "business_approver"} & set(actor["groups"]):
            raise Denied("not allowed")
        rows = svc.state.query("LAUNCHES", reverse=True, limit=50)
        return {"launches": [svc.launch(r["launch_id"]) for r in rows], "suspended": svc.suspended(), "me": {"email": actor["email"], "groups": actor["groups"]},
                "targets": svc.targets, "requirements": REQUIREMENTS}
    if route == "GET /launches/{id}":
        if not {"tpm", "technical_approver", "business_approver"} & set(actor["groups"]):
            raise Denied("not allowed")
        return view(svc, lid)
    if route == "POST /launches/{id}/scenarios":
        if "tpm" not in actor["groups"]:
            raise Denied("only the TPM may evaluate business scenarios")
        a = svc.assess(lid)
        result = scenarios.compare(a, body.get("options"))
        svc.log(lid, "SCENARIO_EVALUATED", actor, fingerprint=a["fingerprint"], recommendation=result["recommendation"], options=result["options"])
        return result
    if route == "POST /launches":
        l, new = svc.submit(actor, body, body.get("idempotency_key"))
        # the execution name makes starting twice impossible; a repeat call repairs a lost start
        sf = boto3.client("stepfunctions")
        try:
            sf.start_execution(stateMachineArn=os.environ["STATE_MACHINE_ARN"], name=l["launch_id"], input=json.dumps({"launch_id": l["launch_id"]}))
        except sf.exceptions.ExecutionAlreadyExists:
            pass
        return {"launch_id": l["launch_id"], "created": new}
    if route == "POST /suspend":
        svc.suspend(actor, body.get("reason"))
        return {"suspended": True}
    if route == "POST /resume":
        svc.resume(actor, body.get("reason"))
        return {"suspended": False}
    if route == "POST /launches/{id}/evidence":
        out = {"sha256": svc.upload(actor, lid, body["requirement"], body["kind"], body["data"])["sha256"]}
    elif route == "POST /launches/{id}/concerns/{concern}":
        out = svc.dismiss(actor, lid, path["concern"], body.get("reason")) or {"closed": True}
    elif route == "POST /launches/{id}/review":
        out = {"state": svc.tpm_decision(actor, lid, body.get("decision"), body.get("note") or "")["state"]}
    elif route == "POST /launches/{id}/release":
        out = {"state": svc.change_release(actor, lid, body.get("commit"))["state"]}
    elif route == "POST /launches/{id}/time":
        svc.launch(lid)
        return svc.record_time(actor, lid, body.get("seconds"), body.get("activity"), body.get("method")) or {"recorded": True}
    else:
        raise Denied("unknown action")
    wake(svc, lid)
    return out


@web
def approvals(svc, actor, path, body, event):
    svc.approve(actor, path["id"], body.get("role"), body.get("decision"), body.get("fingerprint"))
    wake(svc, path["id"])
    return {"recorded": True}


def workflow(event, _ctx=None):
    """Engine steps that need no outside credentials."""
    svc, lid = Service(), event["launch_id"]
    if event["step"] == "tick":
        return engine.tick(svc, lid)
    if event["step"] == "wait":  # called with a task token; the workflow sleeps until woken or timed out
        svc.state.put(f"LAUNCH#{lid}", "WAIT", {"token": event["token"]})
        return {}
    if event["step"] == "save_readings":
        engine.save_readings(svc, lid, event["results"])
        return {}
    if event["step"] == "problem":
        svc.log(lid, "ESCALATED", "system", reason=f"{event.get('where')} kept failing", error=str(event.get("error"))[:300])
        return {}
    raise ValueError("unknown step")


def read_document(event, _ctx=None):
    """Runs with access to the Claude key and to evidence files, and to nothing else."""
    d = event["document"]
    raw = json.loads(boto3.client("s3").get_object(Bucket=os.environ["EVIDENCE_BUCKET"], Key=d["key"])["Body"].read())
    name = next(r["name"] for r in REQUIREMENTS if r["id"] == d["requirement"])
    return {"document": d, "result": reader.read(name, d["kind"], raw["data"], secret("CLAUDE_SECRET")["key"])}


def jira_sync(event, _ctx=None):
    engine.jira_sync(Service(), event["launch_id"], Jira(secret("JIRA_SECRET")))
    return {}


def observe(stack):
    out = boto3.client("cloudformation").describe_stacks(StackName=stack)["Stacks"][0]["Outputs"]
    url = next(o["OutputValue"] for o in out if o["OutputKey"] == "ApiUrl")

    def get(path):
        try:
            with urllib.request.urlopen(url + path, timeout=10) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, {}
        except (OSError, ValueError):
            return 0, {}
    health, data = get("/health")
    return {"health_status": health, "commit": data.get("commit"), "unsigned_status": get("/incidents")[0]}


def release(event, _ctx=None):
    svc, gh, lid = Service(), GitHub(secret("GITHUB_SECRET")), event["launch_id"]
    if event["step"] == "assess":
        engine.start_assessment(svc, lid, event["commit"], gh)
    elif event["step"] == "deploy":
        engine.start_deployment(svc, lid, gh)
    elif event["step"] == "verify":
        return {"finished": engine.verify(svc, lid, gh, observe)}
    return {}


def redeem(event, _ctx=None):
    """Swap a one-time ticket for 15 minutes of access to one test stack."""
    try:
        svc = Service()
        launch = svc.launch(event.get("launch_id"))
        ticket = engine.ticket_for(svc, launch)["ticket"]
        r = svc.redeem(ticket, event.get("commit"), event.get("repo"), event.get("run_id"))
    except (Denied, KeyError, TypeError) as d:
        return {"ok": False, "error": "release authorization unavailable"}
    c = boto3.client("sts").assume_role(RoleArn=os.environ["DEPLOY_ROLE_ARN"], RoleSessionName=r["launch_id"], DurationSeconds=900)["Credentials"]
    return {"ok": True, **r, "credentials": {"id": c["AccessKeyId"], "key": c["SecretAccessKey"], "token": c["SessionToken"]}}
