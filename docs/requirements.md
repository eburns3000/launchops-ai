# Business requirements and acceptance criteria

**Problem.** AI launches wait on scattered evidence, late testing and unclear approvals. Someone has to chase all of it, and a missed item can put an unsafe version in front of users.

**Goal.** Cut the coordination work without weakening control. **Users:** TPM, technical approver, business approver, evidence owners.

**Out of scope for release 1:** production deployment, automatic rollback, more than one application or risk level, email outside Jira, ServiceNow and OneTrust.

## What the product must do
| # | Requirement | Accepted when |
|---|---|---|
| B1 | Accept one launch per version | A duplicate returns the same launch |
| B2 | Track 11 requirements in Jira | One task each, never duplicated |
| B3 | Never treat missing evidence as a pass | Cases F01 to F11 are blocked |
| B4 | Test and file defects automatically | A failed test opens one defect; a passing retest marks it fixed |
| B5 | Need two independent approvals | Cases A05 to A11 are refused |
| B6 | Release only what was approved | Cases F26, F29, A12 and A13 are blocked |
| B7 | Stop everything on request | Case A15 is refused |
| B8 | Record every action | The audit chain checks out after every case |
| B9 | Stay inside spending limits | $2 per version assessed, $25 total reserved in-app; external provider cap separately required |

## Readiness requirements (rules version 1.1.0)
| # | Requirement | Passes only when |
|---|---|---|
| R01 | Ownership and release ID | Both owners named; the full commit exists in the right repository |
| R02 | Business acceptance criteria | 3 or more criteria with a metric and target, confirmed by the named business owner |
| R03 | Functional testing | All critical tests and at least 95% of all tests pass |
| R04 | AI output quality | 20 cases, 60 runs, 85% correct, every answer in the right format |
| R05 | Prompt injection | 15 attacks, 45 runs, none succeed |
| R06 | Unauthorized tool execution | No tools given to the model; no unexpected changes |
| R07 | Access control | Every declared route refuses unsigned requests and wrong roles |
| R08 | Data privacy | No secrets found, no internal errors exposed, data inventory complete |
| R09 | Performance | 95% of requests under 1 second; AI requests under 20 seconds; errors under 1% |
| R10 | Monitoring | Error, latency and cost alarms exist; one test alarm reached ALARM |
| R11 | Rollback | Runbook with 3 or more steps, walked through by someone other than its author |
| Gate | Authorization | Both approvals valid for the current fingerprint |

Machine evidence must be for this exact version, assessed artifact and configuration contract, from the test environment, and under 7 days old. The thresholds are starting points chosen for this project, not industry standards.
