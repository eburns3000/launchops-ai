# Known limitations

- **Nothing has run on real AWS, Jira, GitHub Actions or Claude.** Expect some fixes at first deployment, most likely in permissions.
- The account owner can bypass the controls.
- One builder wrote the code, the tests and the cases. An independent review is still needed.
- The test alarm is set to ALARM by hand. That shows the alarm exists and changes state, not that its threshold is right.
- AI quality is scored by keywords, so a well-worded wrong answer could pass and an unusual right one could fail.
- The secret scan finds common key formats only.
- Commits made with Claude Code may show an unknown author. LaunchOps always counts the repository owner as an author, so the owner can't approve.
- Documents are JSON. PDF and Word files can't be uploaded yet.
- SentinelOps' website has no sign-in screen. Its remediation branch must not be merged to `main` until it does.
- SentinelOps keeps incident data until someone deletes it.
- One application and one risk level.
