# Historical SentinelOps assessment (simulation only)

| Assessment | Functional checks | Release result |
|---|---:|---|
| Original application | 4/13 | NO-GO |
| Model-only change | 10/13 | Not authorized |
| Remediation | 13/13 | NO-GO |

These are the original builder's local test results using the real application handler with simulated AWS and Claude. They have not been independently reproduced against the actual application. The stored remediation decision identified a different Git commit from its underlying test evidence. The comparison is useful as a historical illustration, not acceptance evidence.

The raw historical package, including detailed findings for the existing public application, remains in the owner's private source archive. No historical result is reused as current evidence. A new, commit- and artifact-bound assessment in a dedicated AWS sandbox is mandatory.
