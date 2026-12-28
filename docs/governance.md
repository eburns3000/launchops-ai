# Workflow and governance

| State | Leaves when |
|---|---|
| Collecting evidence | All 11 requirements pass |
| Needs attention | Someone adds evidence or changes the version |
| Ready for TPM review | The TPM routes, returns or rejects |
| Waiting for approval | Both approve, or anything changes |
| Release authorized | The ticket is used once, within 15 minutes |
| Deploying, checking | The running version matches the approved one |
| Released / Failed / Rejected / Test run finished | End |

## Approval authority
| Action | TPM | Technical approver | Business approver | AI |
|---|---|---|---|---|
| Submit a launch, add evidence, suspend | Yes | Yes | Yes | No |
| Close a concern (with a written reason) | Yes | No | No | No |
| Send to approvers, change version, resume | Yes | No | No | No |
| Technical approval | No | Yes | No | No |
| Business approval | No | No | Yes | No |
| Mark a requirement passed, or deploy | No | No | No | No |

The last row is "No" for everyone: only fixed rules do those.

**In a real launch, an approver may not be** the requester, the TPM reviewer, a code author, someone who supplied the evidence, or the other approver. The one exception: the business approver may also confirm the business criteria. If the code authors or the approver's GitHub identity are unknown, approval is refused.

## Configurable roles and test runs
- Roles are set in the `ApprovalPolicy` setting. LaunchOps refuses to start with fewer than two.
- A **test run** lets one person hold several roles, so you can practice alone. It records which independence rules were broken, and it **can never release**: the mode is part of the fingerprint, and ticket creation checks it again.

## Fingerprint
A hash of the launch, version, settings, environment, owners, rule version, mode and all evidence. Any change makes a new fingerprint, so old approvals stop matching. Approvals also expire after 24 hours and need a sign-in within the last 15 minutes.
