# Proposal (ws-devops-docs): drop demo events when demo mode turns off

**Problem.** In `STATQUEST_DEMO=auto`, demo mode turns off as soon as a real source is configured (decision 0003),
but the `mock` events already ingested stay in `raw_events`. A user who tries the demo and then adds their GitHub
token sees 90 days of fictional sleep, steps and mood mixed into their real character, with no way to remove them
from the UI or API (`DELETE /events/...` only accepts `source == "manual"`). Today the only remedy is wiping the data
volume (`make reset` / `docker compose down -v`), which also resets the user's edited `rules.yaml`. The README
documents this as a known limitation.

**Proposed change (core, small).** When the registry decides demo mode is **off** at startup and `raw_events` still
holds rows with `source = 'mock'`, delete them (plus the `mock` row in `connector_state`) and schedule a recompute.
Log one INFO line with the count. With `STATQUEST_DEMO=true` nothing changes.

Alternative with no automatic deletion: allow `DELETE /api/v1/connectors/mock/events` (or extend the 403 rule of
`DELETE /events/{source}/{id}` to `mock`) and add a "Remove demo data" button on the Connectors page.

**Impact.**
* ws-core: a few lines in startup (`Registry` already knows `demo_mode`) + a test. No contract file change for the
  automatic variant; the alternative adds an endpoint to CONTRACTS §4 and `schemas.py`/`types.ts` stay unchanged.
* ws-frontend: none (automatic variant) or one button (alternative).
* ws-devops-docs: README "Bring your own keys" / "Known limitations" drop the `make reset` advice.
* e2e: unaffected (it always runs in demo mode).
