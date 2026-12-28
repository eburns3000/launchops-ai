"""Judge a folder of evidence with the real LaunchOps rules and write the decision.
Usage: assessment_report.py <repo dir> <evidence dir> <title>"""
import json
import pathlib
import subprocess
import sys
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from launchops import RULESET_VERSION  # noqa: E402
from launchops.canonical import release_fingerprint, sha256  # noqa: E402
from launchops.rules import PASS, REQUIREMENTS, evaluate  # noqa: E402

repo, folder, title = sys.argv[1], pathlib.Path(sys.argv[2]), sys.argv[3]
git = lambda *a: subprocess.run(["git", "-C", repo, *a], capture_output=True, text=True).stdout.strip()
commit, now = git("rev-parse", "HEAD"), datetime.now(timezone.utc)
on_github = commit in git("ls-remote", "https://github.com/eburns3000/SentinelOps")
launch = {"launch_id": folder.name, "app": "SentinelOps", "repo": "eburns3000/SentinelOps", "commit": commit, "environment": "test", "config": {}, "policy_mode": "enforced",
          "technical_owner": "eburns3000", "business_owner": ""}
raw = [json.loads(f.read_text()) for f in sorted(folder.glob("R*.json"))]
raw.append({"requirement": "R01", "kind": "github_commit", "data": {"commit": commit, "exists": on_github, "repo": launch["repo"], "authors": sorted(set(git("log", "-1", "--format=%an").split("\n")))}})
ev = [{**e, "source": "machine", "submitted_by": "local-tester", "submitted_at": now.isoformat(), "sha256": sha256(e["data"])} for e in raw]
rows = [{"id": r["id"], "name": r["name"], **dict(zip(("status", "reasons"), evaluate(r["id"], launch, ev, now)))} for r in REQUIREMENTS]
go = all(r["status"] == PASS for r in rows)
result = {"title": title, "decision": "READY FOR TPM REVIEW" if go else "NO-GO", "commit": commit, "commit_is_on_github": on_github, "assessed_at": now.isoformat(timespec="seconds"),
          "ruleset": RULESET_VERSION, "fingerprint": release_fingerprint(launch, ev, RULESET_VERSION),
          "label": "Real application code and real LaunchOps rules. AWS and Claude were simulated on one machine, so this run can fail a requirement but can never pass one that needs the real environment.", "requirements": rows}
(folder / "decision.json").write_text(json.dumps(result, indent=1) + "\n")
md = [f"# {title}", "", f"**Decision: {result['decision']}**", "", f"- Version: `{commit}`" + ("" if on_github else " (local commit, not on GitHub yet)"), f"- Assessed: {result['assessed_at']}", f"- Rules: {RULESET_VERSION}", f"- {result['label']}", "",
      "| # | Requirement | Result | Why |", "|---|---|---|---|"] + [f"| {r['id']} | {r['name']} | {r['status']} | {'; '.join(r['reasons']) or 'Meets the rule'} |" for r in rows]
tests = next(e["data"] for e in raw if e["kind"] == "functional_tests")
md += ["", f"## Functional tests: {tests['passed']} of {tests['total']} passed", "", "| Test | Critical | Result | Saw |", "|---|---|---|---|"] + [f"| {t['name']} | {'yes' if t['critical'] else 'no'} | {'pass' if t['passed'] else 'FAIL'} | {t['saw']} |" for t in tests["tests"]]
(folder / "decision.md").write_text("\n".join(md) + "\n")
print("\n".join(md[2:4] + md[9:22]))
