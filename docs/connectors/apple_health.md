# Apple Health

Import Apple Health exports or send normalized samples from iOS Shortcuts.
The XML importer reads steps (count), walking and cycling distance (meters),
active energy (kcal), resting heart rate (bpm), SDNN heart-rate variability
(ms), sleep (minutes), and workouts (minutes and sport). Mindfulness records
are skipped. The XML importer currently has no Screen Time mapping. Shortcuts
can send any built-in metric kind, including `screen_time` in minutes.

## Import a file

1. Open the Health app on iPhone, tap your profile picture, then choose
   **Export All Health Data** and save the file.
2. Include `apple_health` if you set `STATQUEST_CONNECTORS`. On the Statquest
   Connectors page, upload the ZIP or the bare `export.xml` under Apple Health.
3. For an API upload, send a multipart POST with a `file` field to
   `/api/v1/connectors/apple_health/import`, see [API upload](#api-upload).

The ZIP must contain a single `apple_health_export/export.xml`. Statquest
streams only that member and skips ECGs and route files. The app upload limit
is `STATQUEST_MAX_UPLOAD_MB` (2048 MiB by default). The connector also caps
the uncompressed XML at 8 GiB and the ZIP compression ratio at 250:1. Upload
the bare XML if the archive exceeds the compression-ratio limit and the bare
file fits the configured upload limit. The parser accepts Apple's internal
DTD declarations and rejects entity declarations and external references.
The importer skips individual supported records with invalid dates, quantities,
or units. When this happens, the server logs the number skipped without including
record contents. Large bare XML imports may briefly slow down the app.

Step, distance, and energy records go into local-hour buckets by sample start
time, using `STATQUEST_TIMEZONE`. For each health record type and hour, Statquest
adds up each source/device model's values and keeps the largest total. This
avoids adding Watch and iPhone estimates for the same hour. It can miss activity
recorded across devices in different parts of an hour. Walking and cycling
distance use separate buckets. The importer groups asleep segments into one
session when they overlap or the gap is at most two hours. Only the time covered
by asleep segments counts, with overlaps counted once. The entire session
counts toward the local day of its last asleep segment's end. Longer gaps start
a separate session. A later export with changed sleep-session boundaries can
produce a new session ID.

### API upload

`POST /api/v1/connectors/apple_health/import` takes the export as a multipart
`file` field and answers `{"accepted": n}` with the number of rows it stored.
It is the same route the web UI uses for its upload. Like the UI's other write
routes it needs no token: Docker publishes Statquest only on `127.0.0.1`, a
push-only proxy does not forward it, and the server answers 403 to cross-site
browser requests. Three optional query parameters limit what is imported:

- `since` (exclusive) and `until` (inclusive) are ISO-8601 timestamps with an
  offset or `Z`, such as `until=2026-12-08T15:43:00%2B01:00`. Write a positive
  offset's `+` as `%2B`; a bare `+` is read as a space and gives 422. With both,
  `since` must be earlier than `until`. Each Health sample is compared by its
  start for steps, distance, energy and the other quantities, and by its end for
  sleep segments and workouts. A sample is kept whole when its anchor is after
  `since` and at or before `until`, and the filter runs before samples are
  bucketed into hours or merged into sleep sessions. A sample exactly at `until`
  is therefore imported, which complements a Shortcuts filter that uses a strict
  *is after* at the same instant.
- `kinds` is a comma-separated list of built-in metric kinds, such as
  `kinds=steps,sleep,workout`. Without it, every kind is imported. Stored rows
  of other kinds are left untouched. The rules for the list are in
  [Kind lists](#kind-lists).

An import upserts: a row with the same identity replaces the stored one, and
every other row is added. Steps, distance and energy keep their identity per
type and hour. An hourly bucket an import emits replaces the stored bucket for
that record type and hour. A bound can therefore replace the hour at the bound
with a partial total: which samples count depends on where their anchors fall
relative to the bound. For example, with 100 steps anchored at 08:10 and 200 at
08:30, an `until` of 08:30 keeps both (300), while 08:29:59 keeps only the first
(100). An hour in which no sample survives the filters emits no bucket, so its
stored total stays as it was. A sleep session's identity comes from its
start and end only: a session with the same boundaries replaces the stored row,
even if the segments inside it changed, while a session whose start or end
changed is added as a new row next to the old one.

### Kind lists

Both the import and the delete below validate `kinds` the same way for the
basics and differently for the kinds an export cannot contain. Names are
trimmed of surrounding whitespace.

- **Unknown or empty entries give 422 everywhere.** The detail names each
  rejected entry (an empty one is shown as `''`) and lists the allowed kinds.
- **DELETE accepts every built-in kind**, because Shortcuts can store any of
  them. `kinds=screen_time` is a valid delete.
- **An import whose kinds the export can never produce gives 422.** The export
  importer produces `steps`, `distance`, `active_energy`, `resting_hr`, `hrv`,
  `workout` and `sleep`. `kinds=screen_time` or `kinds=mood` on its own is
  rejected with 422 naming the unsupported kinds.
- **A mixed list on import is accepted.** `kinds=steps,sleep,mood` is stored for
  `steps` and `sleep`, and `mood` is ignored.

## Delete a date range

> **Back up first.** A range delete removes **every** Apple Health row of the
> selected kinds, days and origin: rows from export uploads and rows sent by
> Shortcuts alike. Export-only data, such as a workout Shortcuts never sent, may
> not be recoverable afterwards without a backup or the original export file.
> Copy the `statquest-data` volume before you delete. There is no dry run and no
> guided repair for double-counted days yet.

`DELETE /api/v1/connectors/apple_health/events` removes stored Apple Health
rows by local day and answers `{"deleted": n}`. Manual entries and other
connectors are never affected.

**Do not retry a delete automatically.** Each call deletes whatever matches at
that moment. A repeat answers `{"deleted": 0}` only when no rows match any
more. Rows that arrived after an earlier call, such as a Shortcuts push or an
upload for the same days, kinds and origin, match again and are deleted. If
the response of a delete was lost, an automatic retry can therefore erase new
data that the first call never touched.

- `start` and `end` (required) are inclusive local dates (`YYYY-MM-DD`) in
  `STATQUEST_TIMEZONE`, spanning 1 to 3,660 days. A sleep row is dated by its
  wake-up day (its end, or its start if it has no end). Workouts and all other
  kinds are dated by their start day, the same days the daily totals use.
- `kinds` (optional) follows [Kind lists](#kind-lists); without it every kind
  is deleted.
- `origin` (optional) is `export` for rows from export uploads, `shortcuts`
  for rows sent by Shortcuts (including rows sent before this endpoint
  existed), or `all`, the default, for both.

The call needs `Authorization: Bearer <STATQUEST_WEBHOOK_TOKEN>`, the same
token as a Shortcuts push. Unlike a push, it is also subject to the
cross-site check (403), and a reverse proxy that forwards only the push path
does not forward it, so run it on the Statquest host. A wrong or missing token
gives 401, a server without a token 503, and a malformed date, reversed or
oversized range, unknown kind or invalid origin 422. When rows were deleted,
the server schedules the usual game recompute. Apple Health totals read from
the stored rows change on the next read; the game totals change only after the
scheduled recompute has finished, which is not immediate.

## Send steps from iOS Shortcuts

1. Set a private `STATQUEST_WEBHOOK_TOKEN` in the server's environment and
   restart Statquest. Use a Statquest URL your iPhone can reach.
2. Set the period to yesterday using the start of yesterday as `start` and
   the start of today as `end`. Use the same time zone as
   `STATQUEST_TIMEZONE` for daily totals. Add **Find Health Samples**, choose
   Steps, filter Start Date to yesterday, and grant Health access. Add a
   **Source** filter for one device, such as your Apple Watch. Summing samples
   from both the iPhone and the Watch can count the same steps twice.
3. Use **Get Details of Health Sample** to extract the values and **Calculate
   Statistics** with **Sum** to produce one number for the day. A single-source
   total only covers activity recorded by that device. To use the combined
   daily total shown in the Health app, use **Ask for Input** to enter that
   number in place of the sample query and sum. Format the period boundaries
   as ISO 8601 with offsets. Build one **Dictionary** with `type` set to
   `steps`, `value` set to the total, `start` and `end` set to those
   boundaries, and `aggregate` set to the Boolean `true`.
4. Add **Get Contents of URL** for
   `https://<your-statquest-host>/api/v1/connectors/apple_health/push`. Set
   the method to POST, add the header `Authorization: Bearer <your token>`,
   and choose JSON as the request body. Set `samples` to an array containing
   the dictionary.

   ```json
   {
     "samples": [
       {
         "type": "steps",
         "value": 1234,
         "start": "2025-02-02T00:00:00+01:00",
         "end": "2025-02-03T00:00:00+01:00",
         "aggregate": true
       }
     ]
   }
   ```

5. Run the shortcut once and check that Statquest reports the accepted count.
   A 401 means the Bearer token needs checking. A 503 means push is disabled
   until the server has a token. Check kind, numeric value, and date fields for
   HTTP 400. Each request can contain up to 5 MiB of JSON.

Shortcuts values use the canonical units listed by `/api/v1/metric-kinds`.
Use finite, nonnegative values, mood scores from 1 to 5, and humidity from
0 to 100 percent. Temperature may be negative down to −273.15 °C.
Send one aggregate per metric per period. Resending an aggregate with the
same metric and boundaries replaces its value. This also works for distance
or active energy after conversion to meters or kcal. Individual samples
without `aggregate` are deduplicated by metric, interval, and value. If you
switch from raw samples to period totals, start with a period you have never
pushed or imported for that metric.

If you push a metric from Shortcuts and also import exports, the same activity
can be stored twice under different identities. Set a cutover as described in
[Combining with an export ZIP](../macos/apple-health-shortcuts.md#combining-with-an-export-zip-avoid-double-counting).

## Privacy

Health data stays on your Statquest host. Keep exported files, the webhook
token, and DuckDB backups private. The importer stores normalized events,
with workout sport as the only XML-derived event attribute.

[Export Health data](https://support.apple.com/en-me/guide/iphone/iph5ede58c3d/ios) ·
[Health data source priority](https://support.apple.com/en-us/108779) ·
[Find and Filter actions](https://support.apple.com/guide/shortcuts/intro-to-find-and-filter-actions-apd3c845e881/ios) ·
[Set up an API request in Shortcuts](https://support.apple.com/en-lk/guide/shortcuts/apd58d46713f/ios)
