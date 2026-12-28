# Cost

**No actual cost has been measured. These are estimates.**

| Item | Estimate | Basis |
|---|---|---|
| Testing SentinelOps, per version | $0.80 to $1.50 | About 107 AI calls, 1,500 tokens in, 500 to 1,000 out. **Planned reservation $1.50; may stop before completing all checks** |
| Claude reading documents, per version | $0.02 to $0.10 | 3 documents |
| **One version assessed** | **About $1 to $1.60, subject to actual provider usage** | |
| AWS, per month | Under $5 | 3 secrets at $0.40, light use |

This replaces the first plan's $0.66, which left out the prompt injection runs and the model's thinking. The approved limits have not changed.

At up to $1.60 each, the $25 total covers about 15 assessments. If a version costs more than its limit to test, LaunchOps stops and escalates instead of spending.

Prices used: Claude Sonnet 5.6, $2 per million tokens in and $10 out.

## Corrected control posture

Reservations are atomic and settlements idempotent. A conservative estimate is reserved before each target AI request; the workflow may stop before completing its 105 AI evaluation runs under the existing $1.50 test budget. Unknown charges stay reserved, and any recorded overrun suspends additional work. The provider's dedicated workspace limit is required. These are guardrails, not a guarantee against externally incurred charges. If testing cannot finish within budget, request a new budget decision; never lower quality thresholds to force a pass.
