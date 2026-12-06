# 0016 — Apple Health `kinds=` errors

Date: 2026-12-06 · Decided by: orchestrator · Workstream: health-nits

## Decision

- An unknown `kinds=` entry returns 422 for both range deletion and export import. The detail
  names each rejected entry (including an empty one, shown as `''`) and lists the allowed kinds.
- Range deletion keeps accepting every built-in kind, because Shortcuts uploads can store any of them.
- An export import whose `kinds` contains **only** kinds the export importer never produces
  (for example `kinds=mood`) returns 422 naming them. Before this it returned accepted 0.
- A **mixed** list on import (for example `steps,sleep,mood`) is still accepted, and the
  kinds the export can't contain are ignored.

## Why mixed lists stay accepted

Decision 0015's amendment says recovery uses the same `kinds` list for delete and import. A
user who deletes `steps,sleep,mood` and then re-imports with the same list should not get a
422. The existing test `test_upload_filters_kinds_without_time_bounds` covers this behaviour.

## Follow-up (not scheduled)

The export-supported list derives its quantity kinds from `QUANTITY_TYPES`, but `workout` and
`sleep` are literals. Sharing those constants with the importer, plus a test that imports each
supported kind on its own, would stop the two from drifting (Codex health-nits r1).
