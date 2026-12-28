# Testing

## Results so far
| Level | What ran | Result | Label |
|---|---|---|---|
| Unit tests | Rules, approvals, spending, audit, web handlers | 55 of 55 | Simulated AWS |
| 60 predefined cases, **first run** | Written and committed before running | **55 of 60** | Simulated |
| 60 predefined cases, after fixes | Same cases, unchanged | 60 of 60 | Simulated |
| Browser walkthrough | Submit, evidence, review, both approvals | Completed | Simulated |
| SentinelOps functional tests | Real handler code, before any fix | 4 of 13 | Simulated AWS and Claude |
| Same, after the model fix only | | 10 of 13 | Simulated AWS and Claude |
| Same, after remediation | | 13 of 13 | Simulated AWS and Claude |
| **Real AWS, Jira, GitHub Actions, Claude** | | **Not run** | Needs access |
| **People other than the builder** | | **Not run** | Needs volunteers |

"Simulated" means LaunchOps' own code ran against stand-ins. It shows the logic holds. It doesn't show any integration works.

**What the historical simulated 60 of 60 suggests.** All 45 bad cases were blocked, refused, or (F29, wrong version running) caught and marked failed after deployment. Even if they were a random sample of real problems, the true miss rate could still be about 6 to 7%. They aren't random: the same builder wrote the cases and the code.

## Failures found and fixed
| Found by | Problem | Fix |
|---|---|---|
| V04, V05, V07, A07 | Late results for an old version could replace results for the new one | Results for the current version always win |
| V10 | A $0.00 cost made the audit log look altered | Entries are hashed as the database returns them |
| Code review | A retried step could refund money it had not set aside | Money is set aside once per version |
| Security review | A candidate's build shared a machine with AWS access | Separate jobs on separate machines |
| Security review | A candidate's template could create a role with any rights | Permissions boundary, required at creation |
| Log review | Every normal launch raised a spending alert | Warning levels changed, with tests |

## Reproduce
    python -m pytest -q
    python tools/run_cases.py my-run.json
    tools/local_assessment.sh <SentinelOps folder> /tmp/evidence

Evidence is in `evidence/`: `case-results-run1.json` is the failed first run. `git log --stat` shows the cases were committed before it.

## Independent remediation rerun

134/134 automated tests passed (116 original plus 18 new regression tests) in six local shards on Python 3.12. The test deployment flag was enabled only in isolated mock fixtures. Real AWS/Jira/GitHub/Claude systems remain untested. See `evidence/independent-regression-summary.json`. Historical raw SentinelOps evidence is intentionally not published because it describes an existing public application.
