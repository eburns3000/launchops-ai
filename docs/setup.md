# Setup

Never put a password, key or token in a chat, commit, GitHub variable or workflow input. Do the stages in order. Release stays switched off throughout.

## 1. Create a separate AWS account
1. Sign in to your current AWS account. Open [Add an AWS account](https://console.aws.amazon.com/organizations/v2/home/accounts/add/create). If AWS asks you to create an organization first, accept.
2. Name it `launchops-sandbox`. Use an email that no AWS account uses yet; with Gmail, `you+launchops@gmail.com` works. Keep the role name `OrganizationAccountAccessRole`.
3. Copy the new 12-digit account ID when it appears.
4. In the top-right menu choose **Switch role**. Enter that ID and `OrganizationAccountAccessRole`. This doesn't work from the root user: sign in as an administrator user.

Creating the account this way lets the spending alert work and keeps one bill. Your live apps stay in the original account, which LaunchOps has no access to.

## 2. Prepare the sandbox
In the **sandbox** account, choose region **us-east-1**, open CloudShell and run:

    git clone https://github.com/eburns3000/launchops-ai
    ISOLATED_SANDBOX=yes launchops-ai/infra/bootstrap.sh

Check that the account number is the sandbox's before you answer `y`. The script stops if it finds SentinelOps there.

## 3. Create the keys
| Key | Where | Limits |
|---|---|---|
| Two Claude keys | [Claude Console](https://platform.claude.com), in a new workspace | Workspace spend limit of $25 |
| GitHub token | [Fine-grained tokens](https://github.com/settings/personal-access-tokens/new) | Only `launchops-ai`; Actions read and write; 90 days |
| Jira token | [Atlassian API tokens](https://id.atlassian.com/manage-profile/security/api-tokens) | A free Jira site with a project whose key is `LAUNCH` |

Then, in the same CloudShell, run `launchops-ai/infra/add-secrets.sh` and paste each one. The screen stays blank as you paste.

## 4. Set up GitHub
In the `launchops-ai` repository settings:
- **Branches:** protect `main`; require a pull request.
- **Environments:** create `launchops`, `assess` and `release`. Limit each to the `main` branch.
- **Secrets and variables > Actions:** add variables `AWS_ACCOUNT_ID` (the sandbox) and `JIRA_BASE_URL`, and secret `NOTIFICATION_EMAIL`.

## 5. Deploy
Actions > Deploy LaunchOps > Run workflow, leaving "Enable test-only deployment" unticked. The summary shows the address. Confirm the alert email AWS sends you.

If it fails with "Your account must be verified", AWS is holding back CloudFront on a new account. Open an account support case and ask them to verify the account for CloudFront. Then delete the failed `launchops` stack in CloudFormation and run the workflow again.

## 6. Add people
In Cognito, open `launchops-users` and create each user with a verified email. Set `custom:github_login` to their real GitHub name and add them to one group: `tpm`, `technical_approver` or `business_approver`. **Approvers need a GitHub account**, even if they don't code. Without one, their approval is refused.

## 7. Before any release
Complete the integration checks in [independent-review.md](independent-review.md). Only then may the owner deploy with test release enabled. There is no production workflow.
