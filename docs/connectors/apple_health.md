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
   `/api/v1/connectors/apple_health/import`.

The ZIP must contain a single `apple_health_export/export.xml`. Statquest
streams only that member and skips ECGs and route files. The app upload limit
is `STATQUEST_MAX_UPLOAD_MB` (2048 MiB by default). The connector also caps
the uncompressed XML at 8 GiB and the ZIP compression ratio at 250:1. Upload
the bare XML if the archive exceeds the compression-ratio limit and the bare
file fits the configured upload limit. The parser accepts Apple's internal
DTD declarations and rejects entity declarations and external references.

Step, distance, and energy records go into local-hour buckets by sample start
time, using `STATQUEST_TIMEZONE`. For each health record type and hour, Statquest
adds up each source/device model's values and keeps the largest total. This
avoids adding Watch and iPhone estimates for the same hour. It can miss activity
recorded across devices in different parts of an hour. Walking and cycling
distance use separate buckets. Overlapping or adjacent asleep segments merge,
and awake and In Bed segments are skipped. A later export with changed
sleep-session boundaries can produce a new session ID.

## Send steps from iOS Shortcuts

1. Set a private `STATQUEST_WEBHOOK_TOKEN` in the server's environment and
   restart Statquest. Use a Statquest URL your iPhone can reach.
2. In Shortcuts, add **Find Health Samples** (called **Get Health Samples** on
   some versions). Choose Steps, set your date filter, and grant Health access.
3. Add **Repeat with Each**. Inside it, use **Get Details of Health Sample**
   for Value, Start Date, and End Date. Use **Format Date** with ISO 8601 for
   each date, then build a **Dictionary** with `type` set to `steps`, `value` set
   to the numeric count, and `start` and `end` set to the formatted dates.
   Use the repeat results as the list of dictionaries.
4. Add **Get Contents of URL** for
   `https://<your-statquest-host>/api/v1/connectors/apple_health/push`. Set
   the method to POST, add the header `Authorization: Bearer <your token>`,
   and choose JSON as the request body. Set the `samples` field to the repeat
   results array. A one-sample request looks like this:

   ```json
   {
     "samples": [
       {"type": "steps", "value": 1234, "start": "2025-02-02T08:00:00+01:00", "end": "2025-02-02T09:00:00+01:00"}
     ]
   }
   ```

5. Run the shortcut once and check that Statquest reports the accepted count.
   A 401 means the Bearer token needs checking. A 503 means push is disabled
   until the server has a token. Check kind, numeric value, and date fields for
   HTTP 400. Each request can contain up to 5 MiB of JSON.

Shortcuts values use the canonical units listed by `/api/v1/metric-kinds`.
Repeated identical Shortcuts samples share an ID. Use distinct time ranges for
XML imports and Shortcut pushes if they include the same measurements.

## Privacy

Health data stays on your Statquest host. Keep exported files, the webhook
token, and DuckDB backups private. The importer stores normalized events,
with workout sport as the only XML-derived event attribute.

[Export Health data](https://support.apple.com/en-me/guide/iphone/iph5ede58c3d/ios) ·
[Set up an API request in Shortcuts](https://support.apple.com/en-lk/guide/shortcuts/apd58d46713f/ios)
