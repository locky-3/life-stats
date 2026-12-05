# 0012 — Remove demo events when demo mode turns off

**Context.** Proposal `.agents/proposals/ws-devops-docs-demo-data-cleanup.md`: after trying the demo, a user who
configures a real source keeps 90 days of fictional mock events mixed into their character; the only remedy was
wiping the volume (which also resets their edited rules.yaml).

**Decision.** Accept the automatic variant (no API/schema change): at startup, if demo mode resolves to off and
mock rows exist, core deletes them (+ `connector_state` for mock), logs the count, schedules a recompute.
CONTRACTS §4 amended. Implemented as a ws-core follow-up (Codex author, Claude reviewer). Once merged, devops
docs drop the `make reset` advice for this case (README known limitations).
