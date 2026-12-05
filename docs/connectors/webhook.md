# Webhook

Send measurements from scripts, devices, and automations to
`POST /api/v1/connectors/webhook/push`. The connector accepts all built-in metric kinds and
`custom.*` kinds. Statquest stores the events and any attributes you send in its local database.

1. Generate a random secret with `openssl rand -hex 32`.
2. Save it as `STATQUEST_WEBHOOK_TOKEN` in the Statquest server's `.env` and restart the app.
   If you use `STATQUEST_CONNECTORS`, include `webhook` in the allowlist.
3. Configure your sending client to use that secret in the header
   `Authorization: Bearer <token>`. Use an HTTPS endpoint if the client reaches Statquest over an
   untrusted network.
4. Send JSON with `Content-Type: application/json`.

```json
{"events":[{"id":"desk-2026-03-19T10:00:00Z","kind":"co2","value":724,"ts":"2026-03-19T10:00:00Z","attributes":{"room":"office"}}]}
```

Set `STATQUEST_WEBHOOK_TOKEN` in your shell before running the example.

```sh
curl --fail-with-body http://127.0.0.1:8000/api/v1/connectors/webhook/push \
  -H "Authorization: Bearer ${STATQUEST_WEBHOOK_TOKEN}" \
  -H 'Content-Type: application/json' \
  --data '{"kind":"mood","value":4}'
```

Send one event object or an `events` array of up to 1000 events. The request size limit is 5 MiB.
Use `kind` and `value` for every event. Built-in kinds default to their canonical unit, and
custom kinds require `unit`. Use ISO 8601 timestamps for `ts` and `end_ts`. An omitted `ts`
uses the time of receipt, and timestamps without offsets use `STATQUEST_TIMEZONE`.

Reusing an explicit `id` updates that event. Without an ID, Statquest hashes the event JSON,
including the resolved timestamp. Reordering keys or adding whitespace leaves the hash unchanged.
When both `id` and `ts` are omitted, each push gets a new receipt timestamp and creates a new event.
Send the same `id` or retry the same event with an explicit `ts` to avoid duplicate readings.
Attributes accept up to 32 scalar values.

For HTTP 401, check the client's Bearer token. For HTTP 503, check that the server loaded the
token. For HTTP 400, read the zero-based event index in the error, correct the indicated
field, and resend the batch.
