# Apple Health from iPhone with Shortcuts

The macOS app cannot read HealthKit; that belongs to a later iPhone app. Until then, Shortcuts
automations on your iPhone send steps, sleep and workouts to the Statquest server, and the
**Health** page in the Mac app shows them, with the time of the latest measurement so you can
see whether the automation still runs.

These recipes build on the request format described in
[connectors/apple_health.md](../connectors/apple_health.md). They were written against the
server's API and its tests; menu names in Shortcuts differ slightly between iOS versions.

## Before you start

1. **Token.** Set a long random `STATQUEST_WEBHOOK_TOKEN` in the server's `.env`
   (`openssl rand -hex 32`) and restart the server. Every request needs the header
   `Authorization: Bearer <token>`. Keep the token only in the shortcut.
2. **Reachability.** Docker publishes Statquest on `127.0.0.1` only, which your phone cannot
   reach. Expose **only the push path** over HTTPS as described in
   [security.md](../security.md#exposing-push-endpoints-for-ios-shortcuts) (Tailscale or a
   reverse proxy). Do not bind the whole server to `0.0.0.0`. Below, `https://<host>` is that
   address.
3. **Time zone.** Daily totals use `STATQUEST_TIMEZONE`. Keep your iPhone in the same time zone,
   and format every date as ISO 8601 **with** an offset (*Format Date* → *ISO 8601*, include time).
4. **One source per metric.** The Health app merges iPhone and Apple Watch samples; summing raw
   samples from both counts the same steps twice. In *Find Health Samples*, filter **Source** to
   one device (usually the Watch), or enter the Health app's daily total by hand.

All three recipes end with the same request:

- *Get Contents of URL* `https://<host>/api/v1/connectors/apple_health/push`
- Method **POST**, header `Authorization` = `Bearer <token>`, request body **JSON**
- One field `samples` (Array) holding the dictionaries built by the recipe.

A response like `{"accepted": 2}` means the data arrived. `401`: wrong token. `503`: the server
has no token. `400`: a value, kind or date is malformed.

## How repeats and days work

- **Aggregates** (`"aggregate": true`) are identified by metric + start + end. Sending the same
  window again **replaces** the value, so a shortcut can run several times a day safely, as long
  as the window boundaries stay exactly the same.
- **Single samples** (no `aggregate`) are identified by metric + start + end + value. Sending the
  same sample again is ignored; a sample with a different value is a new event.
- Steps and workouts count on the local day they **start**. Sleep counts on the day it **ends**,
  i.e. the day you wake up.

## Recipe 1 – steps (daily total)

Automation: *Time of Day*, e.g. 07:00 and 22:00, *Run Immediately*.

1. *Date* → **Current Date**; *Adjust Date* → **Get Start of Day** → `Today`.
   *Adjust Date* → subtract 1 day from `Today` → `Yesterday`; add 1 day → `Tomorrow`.
2. For each window (`Yesterday`–`Today`, then `Today`–`Tomorrow`):
   - *Find Health Samples* where **Type** is Steps, **Start Date** is between the two dates,
     **Source** is your Watch (or iPhone).
   - *Get Details of Health Sample* → **Value**; *Calculate Statistics* → **Sum**.
   - *Dictionary*: `type` = `steps`, `value` = the sum (Number), `start` / `end` = the window
     dates formatted as ISO 8601, `aggregate` = `true` (Boolean).
   - *Add to Variable* `Samples`.
3. Send `Samples` as described above.

The morning run finalizes yesterday; the evening run updates today. Because both windows are
fixed day boundaries, every run replaces the earlier value instead of adding to it.

## Recipe 2 – sleep (assigned to the wake-up day)

Automation: *Time of Day*, 12:00, *Run Immediately* (after you are up).

Use a **fixed night window**: from 18:00 yesterday to 12:00 today.

1. `Today` = start of today. `Window start` = `Today` − 6 hours (18:00 yesterday).
   `Window end` = `Today` + 12 hours (12:00 today).
2. *Find Health Samples* where **Type** is Sleep Analysis, **End Date** is between `Window start`
   and `Window end`, **Source** is your Watch, and **Value** is not *In Bed* and not *Awake*
   (keep *Asleep*, *Core*, *Deep*, *REM*).
3. *Repeat with Each* sample: *Get Details* **Duration**, convert to **minutes**, add to a list;
   then *Calculate Statistics* → **Sum** = minutes asleep.
4. *Dictionary*: `type` = `sleep`, `value` = minutes asleep, `start` = `Window start`,
   `end` = `Window end` (ISO 8601), `aggregate` = `true`.
5. Send it.

The window ends today, so the night counts toward **today, the day you woke up**, the same
rule the server applies to imported sleep. Using the fixed window rather than your actual
bedtime and wake time keeps the identity stable: running the shortcut again (or after a late
Watch sync) replaces the night instead of creating a second one. The Mac app therefore shows
12:00 as the time of the latest sleep measurement. Naps after 12:00 count toward the next
day's window.

## Recipe 3 – workouts (one sample each)

Automation: *Time of Day*, e.g. 21:00, or *When a workout ends* where available.

1. *Find Health Samples* where **Type** is Workouts and **Start Date** is in the last 2 days.
2. *Repeat with Each* workout:
   - *Get Details*: **Start Date**, **End Date**, **Duration** (convert to minutes and *Round
     Number* to a whole minute, so a resend produces exactly the same value).
   - *Dictionary*: `type` = `workout`, `value` = minutes, `start` / `end` = the workout's dates
     (ISO 8601). Do **not** set `aggregate`.
   - *Add to Variable* `Samples`.
3. Send `Samples`.

Each workout is identified by its start, end and minutes, so the 2-day overlap between runs is
harmless. Workouts sent from Shortcuts carry no sport name; the full export does.

Example body for all three:

```json
{
  "samples": [
    {"type": "steps", "value": 8412, "start": "2026-12-04T00:00:00+01:00", "end": "2026-12-05T00:00:00+01:00", "aggregate": true},
    {"type": "sleep", "value": 431, "start": "2026-12-04T18:00:00+01:00", "end": "2026-12-05T12:00:00+01:00", "aggregate": true},
    {"type": "workout", "value": 46, "start": "2026-12-05T17:16:00+01:00", "end": "2026-12-05T18:02:00+01:00"}
  ]
}
```

## Combining with an export ZIP (avoid double counting)

The export import and Shortcuts use different identities for the same activity: the export
stores hourly step buckets and detected sleep sessions, Shortcuts stores your daily windows.
If both cover the same day, the server keeps **both** and the day is counted twice. Treat them
as two halves of a timeline that must not overlap:

1. Pick a cutover day, e.g. today.
2. Export Health data **before** turning on the automations and import it once
   (`/api/v1/connectors/apple_health/import` or the web UI). It covers history up to the export.
3. Start the automations so their first window begins **after** the export: steps from the next
   full day, sleep from the next morning, workouts that started after the export.
4. Do not import a newer full export afterwards; it would overlap the Shortcuts days. If you
   need to start over, stop the server, remove the database in `STATQUEST_DATA_DIR`, import the
   new export and restart the automations from that point. (The API deletes only manual
   entries, so overlapping Apple Health events cannot be removed one by one.)

## Checking it works

In the Mac app, **Health → Latest measurements** lists the newest steps, sleep and workout
times; anything older than two days is highlighted. **Settings → Data sources** shows how many
Apple Health events the server holds. If the numbers do not move, run the shortcut by hand and
look at its response.
