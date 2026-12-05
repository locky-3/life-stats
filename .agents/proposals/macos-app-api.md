# Proposal (macos-app): API follow-ups for the native client

Status: proposal. The macOS client works against the current WIP backend (desktop reads at
7fec373) without any of these; each item removes a limitation the client documents.

## 1. Document the desktop reads in CONTRACTS.md §4 (owned by feat/macos-backend)

The client relies on these exact shapes, read from `backend/statquest/api/{data,game,schemas}.py`:

| Method & path | Response | Errors the client maps |
|---|---|---|
| GET `/connectors/github/profile` | `GitHubProfile {login, name?, avatar_id?, repositories[{name, private}], total_contributions?, days[{day, count}]}` | 404 unknown connector and 409 (disabled / missing username or token) → "not connected"; 502 (GitHub refused or unavailable) → "could not load" |
| GET `/connectors/github/avatar/{id}` | image bytes (png/jpeg/webp/gif ≤ 256 KiB), `Cache-Control: private, max-age=3600` | any non-2xx → placeholder |
| GET `/metrics/daily?source=<connector id>` | `list[DailyMetric]` over raw events of that source, local day in `STATQUEST_TIMEZONE`, `end`-anchored kinds by `end_ts` | 422 invalid id |

Please keep 404/409 = unconfigured and 502 = upstream failure stable; the client's state
mapping (`Failure` in `macos/Sources/StatquestKit/States.swift`) and its checks depend on it.

## 2. Overlap between Apple Health export import and Shortcuts pushes

Export imports use hourly / session identities, Shortcuts aggregates use window identities, so a
day covered by both is counted twice, and only `manual` events can be deleted through the API.
`docs/macos/apple-health-shortcuts.md` tells users to keep the two periods disjoint and to reset
the database to start over. Options, in order of preference:

- `POST /connectors/apple_health/import?until=YYYY-MM-DD` (and/or `since=`) to import only part
  of an export, so a newer export can fill history without touching Shortcuts days.
- Or `DELETE /connectors/apple_health/events?start=&end=` (local days) to clear a range before
  re-importing.

## 3. Optional: latest event per source/kind

The client derives "latest measurement" from the newest events it already fetches per kind
(`limit` 10). That is correct but costs one request per kind; a small
`GET /events/latest?source=` returning `{kind: {ts, end_ts, ingested_at}}` would make the
Health and Settings status lines cheaper. Low priority.
