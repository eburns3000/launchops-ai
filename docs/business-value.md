# Business value

**Nothing has been measured yet, so no savings are claimed.**

LaunchOps records these for every launch, from the audit log only: hours to ready, hours to release, minutes with the page open, automated actions, reminders, defects opened and fixed, refused attempts, voided approvals, and AI reading failures.

## How the comparison will run
1. Prepare three equivalent launch packages with planted problems.
2. Three people each handle packages by hand and with LaunchOps, in alternating order.
3. Time by hand is recorded with the `manual` method; LaunchOps time comes from the page timer plus anything done elsewhere.
4. Report the median, the range, and every planted problem missed on either side.

| Measure | By hand | LaunchOps |
|---|---|---|
| Active minutes per launch | not measured | not measured |
| Planted problems missed | not measured | not measured |
| Cost per assessment | not measured | not measured |

The page timer counts time with the page visible, so it can overcount. With three people, results are an early signal, not proof.

## Advisory launch alternatives

Compare full launch, limited rollout, removing an affected feature, and delay. Enter documented estimates for delay duration and daily cost, remediation, probability and impact of an incident, and customers affected. Expected cost = delay duration × daily cost + remediation cost + probability × incident impact. Unknown fields remain unknown; this is an advisory model, not measured savings. Limited rollout and feature removal require their own reassessment. Failed mandatory requirements block full launch irrespective of estimated economic benefit.
