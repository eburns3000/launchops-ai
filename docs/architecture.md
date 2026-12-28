# Architecture

```mermaid
flowchart TB
  P[TPM and approvers, MFA] --> W[Website] --> G[API Gateway checks sign-in]
  G --> A[API function]
  G --> V[Approvals function]
  A --> S[Step Functions]
  S --> E[Engine: rules and next step]
  S --> R[Reader] --> C[Claude]
  S --> J[Jira function] --> JR[Jira]
  S --> L[Release function] --> GH[GitHub Actions]
  GH -->|assess| T1[Throwaway copy of the app]
  T1 -->|results| S3[(Evidence)]
  GH -->|release: present ticket| X[Redeem function]
  X -->|15 minutes of access| GH --> T2[Test environment]
  E & V & A --> D[(State, approvals, tickets, audit)]
```

## How one launch flows
1. A launch is submitted. Step Functions starts, and the engine names each next step from stored facts.
2. GitHub Actions builds the version, deploys a **throwaway copy**, tests it, sends results, and deletes the copy.
3. Claude reads uploaded documents. The engine applies the rules. Jira gets tasks, defects and reminders.
4. When all 11 pass, the TPM reviews and routes. Two approvers sign the same fingerprint.
5. The engine issues a ticket. The protected release workflow identifies the launch; the server resolves and consumes its ticket internally, then grants 15 minutes of sandbox-only access. It promotes the assessed archive after digest verification.
6. LaunchOps asks the running app which commit it is, and confirms that it refuses unsigned requests.

## Components, in plain language
| Component | Why it was chosen | Instead of | What could break it | How to defend it |
|---|---|---|---|---|
| Step Functions | Remembers its place for days, shows every step | n8n: weaker fit for enforced approvals | A stuck step; timers and escalation catch it | "People take days to respond. The process can't live in memory." |
| Seven small Lambda functions | Each gets only its own rights | One server, where one break-in reaches everything | A timeout; retries are safe to repeat | "The part that reads untrusted text can't reach anything that matters." |
| DynamoDB, four tables | Refuses a write if the record exists; rights differ by table | One shared table or a relational database | Two changes at once; the second is refused | "Approvals sit in a table only the approval function can write." |
| S3 evidence folders | The folder proves where evidence came from | Trusting a label inside the file | A misconfigured policy | "You can type 'all tests passed'. You can't put it in the machine folder." |
| Claude API | Reads messy documents | Rules alone can't read free text | Misses or invents a problem | "AI can raise a concern. It can't clear one." |
| Cognito with MFA | Proves who approved | Email approvals, which are easy to forge | A lost phone; the admin resets it | "An approval is only as good as the identity behind it." |
| GitHub Actions | Where engineers already deploy | Deploying from inside LaunchOps | An edited workflow; it still has no access without a ticket | "The pipeline can ask to deploy. It can't decide to." |

**Business value of the design:** controls run by themselves, so adding governance doesn't add meetings.
