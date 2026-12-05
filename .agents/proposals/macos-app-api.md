# Proposal (macos-app): API follow-ups for the native client

Status: proposal (item 1 done, item 2 open after macos-app review round 1). The macOS client works
against the merged backend without these; each open item removes a limitation the client documents.

## 1. Document the desktop reads — done

CONTRACTS.md §11 (merged from `integration`) now specifies `/metrics/daily?source=`, the GitHub
profile (including the required `partial` flag) and the avatar proxy. The client decodes
`partial` and keeps relying on 404/409 = unconfigured and 502 = upstream failure.

## 2. Removing overlapping Apple Health data (needed; no workaround in the current API)

Export imports use hourly / session identities, Shortcuts aggregates use window identities, so a
sample present in both is counted twice. `docs/macos/apple-health-shortcuts.md` now prevents
this with an explicit `Cutover` filter in every recipe. Once overlap has happened anyway, the
current API offers only a partial fix: a Shortcuts **aggregate** (steps, sleep) can be neutralized
by resending its window with value 0. Shortcuts **workouts** (identity includes the value) and
**export rows** cannot be removed or edited at all, because only `manual` events are deletable.
The guide says so plainly and no longer suggests deleting the database (which would also lose
manual entries and other connectors' history and sync state).

Requested, in order of preference:

- `DELETE /connectors/apple_health/events?start=&end=[&kinds=]` (local days, inclusive), token- or
  loopback-protected like other writes, followed by the usual debounced recompute. This makes
  any overlap recoverable without touching other sources.
- `POST /connectors/apple_health/import?until=<ISO timestamp>` (and/or `since=`) to import only
  the part of an export before a cutover, so a newer export can fill history next to the
  Shortcuts period.

## 3. Optional: latest event per source/kind

The client derives "latest measurement" from the newest events it already fetches per kind
(`limit` 10). That is correct but costs one request per kind; a small
`GET /events/latest?source=` returning `{kind: {ts, end_ts, ingested_at}}` would make the
Health and Settings status lines cheaper. Low priority.
