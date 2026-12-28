# Runbook

| Situation | Do this |
|---|---|
| Something looks wrong | Press **Suspend everything**. Any role can. Only the TPM can resume |
| "Needs attention" | Open the launch. The audit log says which requirement or system |
| Jira or GitHub is down | Nothing. It retries every 15 minutes and records each failure |
| Claude is down | Read the document yourself, then close the "not reviewed yet" concern with a reason |
| Ticket expired, or release failed | Read the GitHub run. Submit a new launch for the version |
| Audit log says ALTERED | Suspend. Compare with the hash in the last release run on GitHub. Restore the table to a copy with point-in-time recovery |
| Spending warning | Check the launch's budget line. Limits are in `service.py` and need a reviewed change |
| Approver lost their phone | Reset their MFA in Cognito. They sign in and set it up again |

**Deploy LaunchOps:** merge to `main`, then run the Deploy LaunchOps workflow. Tests run first.
**Undo a LaunchOps deployment:** revert the commit and run it again. Tables and evidence are kept.
**Remove everything:** delete the stacks `sentinelops-test`, `launchops`, then `launchops-bootstrap`. Tables, evidence, secrets and sign-ins are kept on purpose; delete them by hand.
