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

## Privacy

Health data stays on your Statquest host. Keep exported files, the webhook
token, and DuckDB backups private. The importer stores normalized events,
with workout sport as the only XML-derived event attribute.

[Export Health data](https://support.apple.com/en-me/guide/iphone/iph5ede58c3d/ios) ·
[Health data source priority](https://support.apple.com/en-us/108779) ·
[Find and Filter actions](https://support.apple.com/guide/shortcuts/intro-to-find-and-filter-actions-apd3c845e881/ios) ·
[Set up an API request in Shortcuts](https://support.apple.com/en-lk/guide/shortcuts/apd58d46713f/ios)
