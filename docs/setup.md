# Setup — do not provision before approval

No keys or passwords in chat, commits, repository variables or workflow inputs.

1. The public repository is `eburns3000/launchops-ai`. Use only a reviewed branch and protected `main`; create GitHub environments `launchops`, `assess`, and `release`, restricted to main and with appropriate review. Review the attached CI workflows. Release is disabled by default.
2. **Use a dedicated AWS sandbox account** in us-east-1, not the existing live application account. In CloudShell, verify the account ID, clone this repository and run `ISOLATED_SANDBOX=yes launchops-ai/infra/bootstrap.sh`. The script refuses an account with the original SentinelOps stack. Confirm costs before provisioning. Add GitHub variables AWS_ACCOUNT_ID, JIRA_BASE_URL and secret NOTIFICATION_EMAIL.
3. Create an isolated Jira test project with key LAUNCH. Use a dedicated least-privilege test API credential.
4. Fill the empty AWS Secrets Manager entries `launchops/claude`, `launchops/jira`, and `launchops/github` using separate scoped credentials. The model key must belong to a dedicated workspace with the user-approved spend limit. Set a separate sandbox-only SecureString SSM parameter `launchops-sentinelops-test-anthropic-api-key` for the target application; never reuse a production key.
5. Run Deploy LaunchOps with enable_test_release=false. Verify MFA, role restrictions, provider integration, evidence writes, budget accounting, cloud logs and cleanup. Follow [independent-review.md](independent-review.md).
6. The target remediation commit is not yet pushed or approved. Use a nonproduction branch and run the actual assessment before concluding the target is release-ready. Create test accounts in Cognito with verified emails and verified GitHub identities. Enforced approvals need real independent approvers; test-mode approvals never release.
7. The optional test-only release switch is available only after independent acceptance documented by the owner. A budget alarm is not a hard billing cap. No production workflow is provided.
