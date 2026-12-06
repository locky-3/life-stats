# Proposal (macos-app): API follow-ups for the native client

Status: proposal (items 1 and 2 done; item 3 open; a safe guided overlap repair is open, see item 2). The macOS client works
against the merged backend without these; each open item removes a limitation the client documents.

## 1. Document the desktop reads — done

CONTRACTS.md §11 (merged from `integration`) now specifies `/metrics/daily?source=`, the GitHub
profile (including the required `partial` flag) and the avatar proxy. The client decodes
`partial` and keeps relying on 404/409 = unconfigured and 502 = upstream failure.

## 2. Removing overlapping Apple Health data — range delete and bounded import done (0015)

Export imports use hourly / session identities, Shortcuts aggregates use window identities, so a
sample present in both is counted twice. Decision 0015 (`.agents/decisions/0015-apple-health-range-delete.md`,
CONTRACTS.md "Apple Health export and Shortcuts") added both requested operations:

- `DELETE /connectors/apple_health/events?start=&end=[&kinds=][&origin=export|shortcuts|all]`:
  inclusive local days with the daily-metric anchors (sleep on the wake-up day), protected by the
  webhook bearer token and the origin guard. The debounced recompute is scheduled only when the
  call deleted rows.
- `POST /connectors/apple_health/import?since=&until=` (exclusive / inclusive, same anchors as the
  recipes' strict *is after* `Cutover`), plus `kinds=` to filter the export rows by kind before
  they are stored.

Both are documented in `docs/connectors/apple_health.md`, with a warning that a range delete
removes every Apple Health row of the selected kinds, days and origin, export-only data included.

**Still open: a safe guided repair (decision 0017).** Hand-run recipes combining a range delete
with a bounded re-import were tried in `feat/health-docs` and withdrawn after three review rounds:
a date range alone cannot show that the replacement export covers what is deleted (export-only
workouts, a newer ZIP missing older sleep, Shortcuts-only kinds such as `screen_time`).
`docs/macos/apple-health-shortcuts.md` therefore says there is no guided repair yet and keeps the
value-0 workaround for Shortcuts steps and sleep. A safe repair needs backend support, for example
a dry run returning per-kind and per-day counts, or deduplication by origin and identity. It is a
future workstream that needs the user's go-ahead.

## 3. Optional: latest event per source/kind

The client derives "latest measurement" from the newest events it already fetches per kind
(`limit` 10). That is correct but costs one request per kind; a small
`GET /events/latest?source=` returning `{kind: {ts, end_ts, ingested_at}}` would make the
Health and Settings status lines cheaper. Low priority.
