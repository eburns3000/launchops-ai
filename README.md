# LaunchOps AI

LaunchOps takes an AI application from "we want to launch this" to an approved, verified release. It collects evidence, chases what is missing, runs tests, files defects, gets two independent approvals, and releases only the exact version that was approved.

**AI does the reading. Fixed rules and named people make every decision that carries risk.**

> **Status (December 27, 2026): built and tested in simulation. Not deployed.** No real AWS, Jira, GitHub Actions or Claude call has been made by this system yet. See [docs/testing.md](docs/testing.md).

## What it does by itself
- Creates a Jira task for each of 11 requirements, with owner and due date
- Has Claude read uploaded documents and raise concerns
- Tests the application in a throwaway copy, then opens defects for failures
- Sends up to three reminders, then escalates
- Retests a new version and closes the loop on fixed defects
- Issues a one-time release ticket, starts one deployment, and checks what is really running

## What it can never do
- Pass a requirement because an AI, or a person, says so
- Release without two different, independent approvers
- Release anything if the version, settings or evidence changed after approval
- Release to production, or touch the live SentinelOps app

## Try it on your own machine
Needs Python 3.13.

    pip install -r requirements-dev.txt
    python -m pytest -q
    python tools/demo_server.py 8080

Open http://127.0.0.1:8080, then in the browser console run `sessionStorage.setItem('token','demo')` and reload. Everything in the demo is simulated. To act as someone else, open `/as/tech`, `/as/biz`, `/as/dev` or `/as/tpm`, then go back.

## Where things are
| Folder | Contents |
|---|---|
| `src/launchops` | Rules, approvals, workflow engine, integrations |
| `infra` | AWS definition, workflow, permissions, one-time setup |
| `web` | Interface |
| `targets/sentinelops` | Tests for the first application |
| `tests` | Unit tests and the 60 predefined cases |
| `evidence` | Results, including failures |
| `docs` | [Requirements](docs/requirements.md), [architecture](docs/architecture.md), [governance](docs/governance.md), [security](docs/security.md), [decisions](docs/decisions.md), [testing](docs/testing.md), [setup](docs/setup.md), [runbook](docs/runbook.md), [cost](docs/cost.md), [business value](docs/business-value.md), [limitations](docs/limitations.md) |

Built with Claude Code. Product ownership, scope, governance and acceptance: Elijah Burns.

## Independent review update (December 27, 2026)

The corrected release candidate passed 134/134 local simulated tests (116 original and 18 independent-review regressions). It includes atomic retry-safe budgets, consistent evidence provenance, assessed-artifact promotion, protected release tickets, approval expiry recovery, sandbox-only credential configuration, and an advisory business-impact scenario comparison. The deployment gate defaults to disabled until actual integration acceptance; **this is not a production deployment**. See [independent review](docs/independent-review.md) and [setup](docs/setup.md). Historical SentinelOps results are summarized in [evidence/sentinelops-summary.md](evidence/sentinelops-summary.md).
