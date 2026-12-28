# Security

## Threats and controls
| Threat | Control | Tested by | What remains |
|---|---|---|---|
| Instructions hidden in a document | Reader has no access to anything but documents and Claude; replies must match a fixed shape; replies only add concerns | A01, A02 | Claude may miss a real problem |
| Fake test results | Only the tester's role can write machine evidence | F13, A03 | A dishonest owner can still upload a misleading document |
| Candidate code attacking the pipeline | Its build runs on a separate machine with no AWS access | Design review | Its build output is still deployed to the throwaway copy |
| A template asking for excessive rights | Permissions boundary; roles without it can't be created | Lint only | Needs a real AWS test |
| Forged, replayed or old approvals | Verified sign-in, one record per role, fingerprint, 15-minute sign-in, 24-hour life | A05 to A07 | A stolen, signed-in device |
| Self-approval | Five independence checks, made at approval and again at release | A08 to A11 | Someone with two accounts |
| Unauthorized deployment | One-time ticket; GitHub's own role can only present it | A12, A13 | The account owner, below |
| Damage to the live app | Explicit deny on every live resource, in every deployment role | Lint only | Needs a real AWS test |
| Commands hidden in settings | Strict pattern on every setting | A04 | None known |
| Altered audit log | Services can't update or delete; entries are chained; the latest hash is printed in the GitHub log at release | Unit tests | See below |
| Runaway cost | Money is set aside before each call | Unit tests | The tester estimates if the app reports no usage |

**The owner can bypass this.** Whoever administers the AWS account and GitHub repository can change code, roles and records. In a company, separate teams would hold those. Audit changes would be detectable, not impossible.

## AWS rights by job
| Role | Can | Cannot |
|---|---|---|
| API | Write state, uploads, confirmations; start the workflow | Write approvals or tickets |
| Approvals | Write approvals | Write state, tickets or evidence |
| Engine | Write state and tickets | Reach any outside system |
| Reader | Read uploads, use the Claude key | Everything else, including the audit log |
| Jira / Release | Use their one secret, write state | Create tickets or approvals, deploy |
| Redeem | Mark a ticket used, lend deployment access | Create tickets |
| GitHub `release` | Call Redeem | Deploy on its own |
| GitHub `assess` | Manage the throwaway stack, write machine evidence | Touch the test or live stack |

Known breadth: the role that deploys LaunchOps itself can manage all Cognito and CloudFront resources, because new ones have no name to limit by. It is used only from the protected `launchops` environment.
