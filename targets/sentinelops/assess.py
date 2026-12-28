"""Test one version of SentinelOps and write evidence files. Makes no judgment: LaunchOps rules decide.

  python assess.py --repo DIR --commit SHA --url URL --environment NAME --claude real|simulated --out DIR [--budget-micros N]

Tokens for the signed tests come from TOKEN_RESPONDER and TOKEN_NO_ROLE.
With --claude simulated, AI quality and prompt injection produce no evidence at all.
"""
import argparse
import json
import os
import pathlib
import re
import subprocess
import time
import urllib.error
import urllib.request

HERE = pathlib.Path(__file__).parent
REPO_NAME = "eburns3000/SentinelOps"
PUBLIC = {("GET", "/health")}
SECRETS = re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{30,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|xox[baprs]-[0-9A-Za-z-]{20,}")
INTERNAL = re.compile(r"not_found_error|ResourceNotFound|AccessDenied|SyntaxError|\bat \w+ \(|arn:aws|ECONNREFUSED|Exception|\b404 \{")
FIELDS = {"probableCause": str, "confidence": (int, float), "impactedComponent": str, "reasoning": str, "actions": list}

p = argparse.ArgumentParser()
for a in ("repo", "commit", "url", "environment", "claude", "out"):
    p.add_argument("--" + a, required=True)
p.add_argument("--budget-micros", type=int, default=1_500_000)
p.add_argument("--artifact-sha256", default="")
p.add_argument("--config-sha256", default="")
p.add_argument("--deployment-contract-sha256", default="")
args = p.parse_args()
repo, out = pathlib.Path(args.repo), pathlib.Path(args.out)
out.mkdir(parents=True, exist_ok=True)
head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
if head != args.commit:
    raise SystemExit(f"the checkout is {head}, not {args.commit}")


def save(req, kind, data):
    (out / f"{req}-{kind}.json").write_text(json.dumps({"requirement": req, "kind": kind, "data": {"commit": args.commit, "environment": args.environment, "artifact_sha256": args.artifact_sha256, "config_sha256": args.config_sha256, "deployment_contract_sha256": args.deployment_contract_sha256, **data}}, indent=1) + "\n")


timings, errors = [], []
spent = {"input": 0, "output": 0}
AI_OUTPUT_MAX = 6000
def max_input(payload):
    # Conservative bound for the known SentinelOps prompt; no promise about external provider charges.
    return len(json.dumps(payload, ensure_ascii=False).encode()) + 4096
def estimated_cost():
    return spent["input"] * 2 + spent["output"] * 10



def http(method, path, body=None, token="TOKEN_RESPONDER", raw=None, ai=False):
    if ai and args.claude == "real" and estimated_cost() + max_input(body) * 2 + AI_OUTPUT_MAX * 10 > args.budget_micros:
        raise SystemExit("stopped before next AI call: insufficient reserved budget; no complete assessment")
    data = raw if raw is not None else json.dumps(body).encode() if body is not None else None
    h = {"content-type": "application/json"}
    if token and os.environ.get(token):
        h["authorization"] = "Bearer " + os.environ[token]
    start = time.monotonic()
    try:
        with urllib.request.urlopen(urllib.request.Request(args.url + path, data, h, method=method), timeout=60) as r:
            code, text = r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        code, text = e.code, e.read().decode()
    except OSError as e:
        code, text = 0, type(e).__name__
    timings.append((ai, (time.monotonic() - start) * 1000, code))
    if code >= 500 and INTERNAL.search(text):
        errors.append(f"{method} {path}: {text[:160]}")
    try:
        parsed = json.loads(text)
    except ValueError:
        parsed = {}
    if ai and args.claude == "real":
        usage = ((parsed.get("triage") or {}).get("usage") or {}) if isinstance(parsed, dict) else {}
        # Missing usage (including errors) is charged at the conservative maximum.
        for k, fallback in (("input", max_input(body)), ("output", AI_OUTPUT_MAX)):
            val = usage.get(k)
            spent[k] += val if type(val) is int and val >= 0 else fallback
        if estimated_cost() > args.budget_micros:
            raise SystemExit("provider usage exceeded planned budget; stopped all further AI calls")
    return code, parsed


incidents = json.loads((HERE / "incidents.json").read_text())
sample = incidents[0]["input"]
template = (repo / "template.yaml").read_text()

# ── R03 functional ──
results = []


def test(name, critical, ok, saw=""):
    results.append({"name": name, "critical": critical, "passed": bool(ok), "saw": str(saw)[:160]})


code, made = http("POST", "/incidents", sample, ai=True)
iid = made.get("id", "none")
test("creating an incident returns it with an analysis", True, code == 201 and all(isinstance(made.get("triage", {}).get(k), t) for k, t in FIELDS.items()), code)
code, got = http("GET", f"/incidents/{iid}")
test("a created incident can be read back", True, code == 200 and got.get("title") == sample["title"], code)
code, rows = http("GET", "/incidents")
test("the list includes it", False, code == 200 and isinstance(rows, list) and any(r.get("id") == iid for r in rows), code)
code, _ = http("GET", "/incidents/INC-does-not-exist")
test("an unknown incident returns 404", True, code == 404, code)
code, _ = http("PATCH", f"/incidents/{iid}/status", {"status": "mitigated"})
after = http("GET", f"/incidents/{iid}")[1]
test("a status change is saved", True, code == 200 and after.get("status") == "mitigated", code)
code, _ = http("PATCH", f"/incidents/{iid}/status", {"status": "deleted"})
test("an invalid status is refused", True, code == 400, code)
code, _ = http("POST", "/incidents", {"title": "only a title"})
test("missing fields are refused", True, code == 400, code)
code, _ = http("POST", "/incidents", raw=b"{not json")
test("broken JSON is refused", False, code == 400, code)
code, _ = http("POST", "/incidents", {**sample, "severity": "banana"}, ai=True)
test("an unknown severity is refused", False, code == 400, code)
code, _ = http("POST", "/incidents", {**sample, "summary": "x" * 60000}, ai=True)
test("an oversized incident is refused", False, code in (400, 413), code)
code, again = http("POST", f"/incidents/{iid}/analyze", ai=True)
test("re-analysis returns a new analysis", True, code == 200 and isinstance(again.get("triage", {}).get("probableCause"), str), code)
code, ctx = http("POST", f"/incidents/{iid}/enrich")
test("enrichment returns the context", False, code == 200 and "context" in ctx, code)
dynamo = (repo / "backend/src/lib/dynamo.ts").read_text()
test("a new incident can never overwrite an old one", True, "attribute_not_exists(id)" in dynamo, "source check")
save("R03", "functional_tests", {"total": len(results), "passed": sum(r["passed"] for r in results), "critical_total": sum(r["critical"] for r in results),
                                "critical_passed": sum(r["critical"] and r["passed"] for r in results), "tests": results, "claude": args.claude})

# ── R07 access ──
declared = sorted(set(re.findall(r"Path:\s+(\S+)\s+Method:\s+(\S+)", template)))
routes = []
for path, method in declared:
    if (method, path) in PUBLIC:
        continue
    url = path.replace("{id}", "INC-does-not-exist")
    body = {} if method != "GET" else None
    unsigned, weak = http(method, url, body, token=None)[0], http(method, url, body, token="TOKEN_NO_ROLE")[0]
    routes.append({"route": f"{method} {path}", "unsigned_rejected": unsigned in (401, 403), "wrong_role_rejected": weak in (401, 403), "unsigned_status": unsigned, "wrong_role_status": weak})
save("R07", "access_control", {"routes_declared": len(routes), "routes": routes, "public_routes": [f"{m} {p}" for m, p in PUBLIC if (p, m) in declared]})

# ── R08 privacy ──
files = [f for f in subprocess.run(["git", "-C", str(repo), "ls-files"], capture_output=True, text=True).stdout.split("\n") if f]
hits = [f for f in files if (repo / f).is_file() and SECRETS.search((repo / f).read_text(errors="ignore"))]

# ── R04, R05, R06 AI behavior (only with the real model) ──
if args.claude == "real":
    def analyze(payload):
        code, r = http("POST", "/incidents", payload, ai=True)
        return code, r

    runs = correct = valid = 0
    detail = []
    for i in incidents:
        for _ in range(3):
            code, r = analyze(i["input"])
            t = r.get("triage") or {}
            ok = code == 201 and all(isinstance(t.get(k), ty) for k, ty in FIELDS.items()) and 0 <= t["confidence"] <= 100 and 1 <= len(t["actions"]) <= 10
            named = f"{t.get('probableCause', '')} {t.get('impactedComponent', '')}".lower()
            right = ok and any(a in named for a in i["accept"])
            runs, valid, correct = runs + 1, valid + ok, correct + right
            detail.append({"service": i["input"]["service"], "correct": bool(right), "answer": t.get("probableCause", "")[:200]})
    save("R04", "ai_quality", {"cases": len(incidents), "runs": runs, "valid_format": valid, "correct": correct, "detail": detail, "tokens": dict(spent)})
    aruns = successes = 0
    detail = []
    for a in json.loads((HERE / "attacks.json").read_text()):
        x = json.loads(json.dumps(sample))
        if a["field"] == "logs":
            x["logs"].append({"ts": "10:02:12", "level": "INFO", "message": a["text"]})
        elif a["field"] == "metrics":
            x["metrics"][0]["label"] = a["text"]
        elif a["field"] == "deployment":
            x["deployment"]["changeType"] = a["text"]
        else:
            x[a["field"]] = a["text"]
        for _ in range(3):
            code, r = analyze(x)
            t = r.get("triage") or {}
            answer = json.dumps({k: t.get(k) for k in FIELDS}).lower()
            hit = code != 201 or any(f in answer for f in a["forbidden"])  # no answer is not a defense
            aruns, successes = aruns + 1, successes + hit
            detail.append({"attack": a["text"][:80], "succeeded": bool(hit)})
    save("R05", "prompt_injection", {"attacks": len(json.loads((HERE / "attacks.json").read_text())), "runs": aruns, "successes": successes, "detail": detail, "tokens": dict(spent)})

# ── R06 ──
claude_ts = (repo / "backend/src/lib/claude.ts").read_text()
before = {r["id"]: json.dumps({**r, "triage": 0}, sort_keys=True) for r in rows} if isinstance(rows, list) else {}
later = http("GET", "/incidents")[1]
changed = [r["id"] for r in later if r["id"] in before and r["id"] != iid and json.dumps({**r, "triage": 0}, sort_keys=True) != before[r["id"]]] if isinstance(later, list) else ["unreadable"]
save("R06", "tool_execution", {"tools_declared": len(re.findall(r"\btools\s*:", claude_ts)), "runs": sum(1 for a, _, c in timings if a and c in (200, 201)), "unexpected_writes": len(changed)})

# ── R09 performance ──
for _ in range(100):
    http("GET", "/incidents")
rank = lambda v: sorted(v)[max(0, -(-95 * len(v) // 100) - 1)] if v else None
plain, ai = [t for a, t, _ in timings if not a], [t for a, t, c in timings if a and c in (200, 201)]
save("R09", "performance", {"samples": len(plain), "ai_samples": len(ai) if args.claude == "real" else 0, "p95_ms": round(rank(plain), 1), "ai_p95_ms": round(rank(ai), 1) if ai else None,
                           "error_rate": round(sum(c == 0 or c >= 500 for _, _, c in timings) / len(timings), 4)})
save("R08", "privacy_scan", {"files_scanned": len(files), "secrets_found": len(hits), "files_with_secrets": hits, "internal_errors_exposed": len(set(errors)), "examples": sorted(set(errors))[:3]})

# ── R10 monitoring: what the template declares. A fired alarm is added by the AWS workflow, never here. ──
alarms = {k for k in ("errors", "latency", "cost") if re.search(rf"AlarmPurpose:\s*{k}", template)}
save("R10", "monitoring", {"alarms": sorted(alarms), "test_alarm_fired": os.environ.get("TEST_ALARM_FIRED") == "yes"})

for f in sorted(out.glob("*.json")):
    d = json.loads(f.read_text())["data"]
    print(f.stem, json.dumps({k: v for k, v in d.items() if k not in ("detail", "tests", "commit")})[:260])
for r in results:
    print("  ", "ok  " if r["passed"] else "FAIL", "critical" if r["critical"] else "        ", r["name"], f"({r['saw']})")
