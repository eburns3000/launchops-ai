# Architecture decisions

1. **AI can add concerns, never clear them.** A persuaded model can then cause delay, not a release. Cost: a person must close false alarms.
2. **Approvals attach to a fingerprint, not a launch.** This is what makes "approved" mean something after a change. Cost: small edits need fresh approvals.
3. **Authorization is a gate, not evidence.** Approvals can't be an input to the review that precedes them. So there are 11 requirements plus a gate.
4. **A one-time ticket instead of standing access.** GitHub holds no deployment rights. Cost: one more moving part.
5. **Tests run in a throwaway copy, before approval.** The approved test environment can't also be the place that decides whether to approve. *This differs from the first plan, where a Lambda ran the tests.* It uses the approved tools, adds no service, and allows real load and alarm tests.
6. **Jira sends the reminders.** No email service to add, and the conversation stays on the task. Jira's free plan limits email to 100 a day.
7. **Requirements are fixed when the retest passes,** not when someone moves a Jira card.
8. **Two approval modes.** Testing alone is practical, and a test run can never become a release.
9. **Sonnet 5.6 at low effort.** SentinelOps answers must arrive within API Gateway's 30-second limit.
10. **Build and deployment on separate machines.** Found in security review: a candidate's build could otherwise have forged its own results.
11. **No automatic rollback.** Rolling back is a decision with data consequences. It goes through LaunchOps as a new launch.
