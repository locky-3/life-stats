# Manual Entry

Use the Manual Entry form to record a measurement yourself. You can enter any built-in metric or a
`custom.*` measurement. Built-in metrics default to their canonical unit. Supply a unit for custom
measurements.

No credentials or connector-specific environment variables are required. Statquest enables this
connector automatically. Manual entries and notes are stored in the local database.

You can also send JSON to `POST /api/v1/manual-entries` on your Statquest instance.

```json
{"kind":"learning","value":35,"note":"Read a chapter on database indexing"}
```

If you omit `ts`, Statquest uses the time of submission. Supply ISO 8601 timestamps for past
measurements and optionally include `end_ts` for a session. A timestamp without an offset uses
`STATQUEST_TIMEZONE`. The Events view lets you delete a mistaken manual entry. Each submission
creates a separate row, so check the Events view before retrying a request with an uncertain outcome.

If validation fails, check `GET /api/v1/metric-kinds` for kind names and units. Notes may have up
to 500 characters, and `end_ts` must be at or after `ts`.
