"""Run the 60 predefined cases and write what actually happened."""
import datetime
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests/cases"))
from scenarios import CASES, play  # noqa: E402

git = lambda *a: subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True).stdout.strip()
rows = []
for c in CASES:
    ok, what = play(c)
    rows.append({"id": c["id"], "group": c["group"], "name": c["name"], "expected": c["expect"], "actual": what, "result": "PASS" if ok else "FAIL"})
out = {"run_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"), "label": "SIMULATED: real LaunchOps code with stand-ins for AWS, Jira, GitHub and Claude",
       "code_commit": git("rev-parse", "HEAD"), "uncommitted_changes": bool(git("status", "--porcelain", "src", "infra", "tests")),
       "cases_first_committed": git("log", "--diff-filter=A", "--format=%h %cI", "--", "tests/cases/cases.json"),
       "passed": sum(r["result"] == "PASS" for r in rows), "total": len(rows), "cases": rows}
name = sys.argv[1] if len(sys.argv) > 1 else "case-results.json"
(ROOT / "evidence" / name).write_text(json.dumps(out, indent=1) + "\n")
print(f"{out['passed']}/{out['total']} passed")
for r in rows:
    if r["result"] == "FAIL":
        print(r["id"], r["name"], "| expected", r["expected"], "| got", r["actual"])
