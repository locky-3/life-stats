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
  as the window boundaries stay exactly the same instants.
- **Single samples** (no `aggregate`) are identified by metric + start + end + value. Sending the
  same sample again is ignored; a sample with a different value is a new event.
- Steps and workouts count on the local day they **start**. Sleep counts on the day it **ends**,
  i.e. the day you wake up.
- Every recipe filters with *is after* and *is before*. A sample that starts (steps) or ends
  (sleep) exactly on a window boundary, to the second, is skipped rather than counted in two
  windows.

## The cutover date (all recipes)

Each shortcut begins with a fixed **Cutover** date. Shortcuts only ever send Health samples that
start (steps) or end (sleep, workouts) after it, and no window starts before it.

- **You never import an export ZIP:** use a date in the past, e.g. `2000-01-01T00:00:00Z`. The
  filters then never drop anything.
- **You import an export ZIP once:** use the minute after the export finished, see
  [Combining with an export ZIP](#combining-with-an-export-zip-avoid-double-counting).

In Shortcuts: *Text* `2026-12-08T15:43:00+01:00` → *Get Dates from Input* → *Set Variable*
`Cutover`. Below, "clamp `Window start`" means: *If* `Cutover` *is after* `Window start`, set
`Window start` to `Cutover`; then, *If* `Window start` *is not before* `Window end`, skip this window
(send nothing for it).

## Recipe 1 – steps (daily total)

Automation: *Time of Day*, e.g. 07:00 and 22:00, *Run Immediately*.

1. *Date* → **Current Date**; *Adjust Date* → **Get Start of Day** → `Today`.
   *Adjust Date* → subtract 1 day from `Today` → `Yesterday`; add 1 day → `Tomorrow`.
   Set `Cutover` as above.
2. For each window (`Yesterday`–`Today`, then `Today`–`Tomorrow`):
   - `Window start` = the first date, `Window end` = the second. Clamp `Window start`.
   - *Find Health Samples* where **Type** is Steps, **Start Date** *is after* `Window start`,
     **Start Date** *is before* `Window end`, **Source** is your Watch (or iPhone).
   - *Get Details of Health Sample* → **Value**; *Calculate Statistics* → **Sum**.
   - *Dictionary*: `type` = `steps`, `value` = the sum (Number), `start` = `Window start`,
     `end` = `Window end` (ISO 8601), `aggregate` = `true` (Boolean).
   - *Add to Variable* `Samples`.
3. Send `Samples` as described above.

The morning run finalizes yesterday; the evening run updates today. Because every window has
fixed boundaries, each run replaces the earlier value instead of adding to it. On the cutover day
the window is `Cutover`–midnight, and it is the same window on every run that day and the next
morning.

## Recipe 2 – sleep (assigned to the wake-up day)

Automation: *Time of Day*, 12:00, *Run Immediately* (after you are up).

Use **fixed noon-to-noon windows**: the window for today runs from 12:00 yesterday to 12:00 today.
Consecutive windows touch, so every sleep sample belongs to exactly one window, the one that
contains its **end time** (except a sample ending exactly at 12:00:00, which the strict filters
skip; see below):

| Sample ends | Counts toward |
|---|---|
| 12:00 yesterday – 12:00 today (the night, a morning nap, **and yesterday's afternoon or evening nap**) | today |
| 12:00 today – 12:00 tomorrow (today's afternoon nap and tonight) | tomorrow |

So an afternoon nap counts toward the **next** day, together with the night that follows it.
(The export import assigns a nap to the day it ends; Shortcuts assigns whole windows, so the two
differ only for naps that end between 12:00 and midnight.)

**Build both noon boundaries from the calendar date, never as midnight ± 12 hours.** *Get Start
of Day* followed by *Adjust Date* + 12 hours adds twelve *elapsed* hours, which is not 12:00 on
the two days a year when the clocks change. In Europe/Warsaw on 29 March 2026 (clocks go forward)
it gives 13:00, so the window ending that day overlaps the next one by an hour and a nap ending at
12:30 can be counted twice. On 25 October 2026 (clocks go back) it gives 11:00, leaving an hour
that no window covers, so a nap ending at 11:30 is lost. Writing the date with the time 12:00 and
reading it back as a date gives local noon on that calendar day, with that day's own offset.

1. *Date* → **Current Date** → *Set Variable* `Now`.
2. `Window end` (12:00 today):
   *Format Date* `Now` → Date Format **Custom**, format string `yyyy-MM-dd` (time **None**).
   *Text* `[Formatted Date] 12:00` → *Get Dates from Input* → *Set Variable* `Window end`.
3. `Window start` (12:00 yesterday):
   *Adjust Date* `Now` → **Subtract** 1 **day**; *Format Date* that → Custom `yyyy-MM-dd`.
   *Text* `[Formatted Date] 12:00` → *Get Dates from Input* → *Set Variable* `Window start`.
   (The automation runs around noon, so subtracting one day always lands on yesterday's date,
   even on a 23- or 25-hour day. Only the date part of that result is used.)
4. Set `Cutover`; clamp `Window start`.
5. *Find Health Samples* where **Type** is Sleep Analysis, **End Date** *is after* `Window start`,
   **End Date** *is before* `Window end`, **Source** is your Watch, and **Value** is not *In Bed*
   and not *Awake* (keep *Asleep*, *Core*, *Deep*, *REM*).
6. *Repeat with Each* sample: *Get Details* **Duration**, convert to **minutes**, add to a list;
   then *Calculate Statistics* → **Sum** = minutes asleep.
7. *Dictionary*: `type` = `sleep`, `value` = minutes asleep, `start` = `Window start`,
   `end` = `Window end` (each through *Format Date* → *ISO 8601* with time, so each carries its
   own offset), `aggregate` = `true`.
8. Send it.

*Get Dates from Input* reads text without an offset in the iPhone's current time zone, which is
why the iPhone must use the server's time zone (see the setup). Because tomorrow's run builds its
`Window start` from the same calendar date that today's run used for `Window end`, the two are
the **same instant**: neighbouring windows never overlap and never leave a gap. Around the clock
changes the windows simply have a different length:

| Wake-up day (Europe/Warsaw) | `start` | `end` | Length |
|---|---|---|---|
| 29 March 2026 | `2026-03-28T12:00:00+01:00` | `2026-03-29T12:00:00+02:00` | 23 h |
| 30 March 2026 | `2026-03-29T12:00:00+02:00` | `2026-03-30T12:00:00+02:00` | 24 h |
| 25 October 2026 | `2026-10-24T12:00:00+02:00` | `2026-10-25T12:00:00+01:00` | 25 h |
| 26 October 2026 | `2026-10-25T12:00:00+01:00` | `2026-10-26T12:00:00+01:00` | 24 h |

The Mac app does not send sleep itself, but `SleepWindow` in StatquestKit models exactly this
construction, and `swift run StatquestKitChecks` checks the rows above plus every day of 2026 in
five time zones (each window ends at local 12:00:00 and starts where the previous one ended). As
with every recipe, a sample ending exactly on 12:00:00 matches neither strict filter: it can be
skipped, never counted twice. The checks apply both filters strictly, as written in step 5
(`SleepWindow.counts`), and cover a sample ending exactly at 12:00:00, and one second either side,
on both clock-change days and an ordinary day.

The window ends at 12:00 today, so the total counts toward **today, the day you woke up**, the
same rule the server applies to imported sleep. The fixed window keeps the identity stable:
running the shortcut again (or after a late Watch sync) replaces the total instead of adding a
second one. The Mac app therefore shows 12:00 as the time of the latest sleep measurement. A
window that has not ended yet is never sent, because the automation runs at its end; if you run
the shortcut by hand before 12:00, the next run at 12:00 replaces that partial total.

## Recipe 3 – workouts (one sample each)

Automation: *Time of Day*, e.g. 21:00, or *When a workout ends* where available.

1. Set `Cutover`. *Find Health Samples* where **Type** is Workouts, **Start Date** is in the last
   2 days, and **End Date** *is after* `Cutover`.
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
    {"type": "sleep", "value": 431, "start": "2026-12-04T12:00:00+01:00", "end": "2026-12-05T12:00:00+01:00", "aggregate": true},
    {"type": "workout", "value": 46, "start": "2026-12-05T17:16:00+01:00", "end": "2026-12-05T18:02:00+01:00"}
  ]
}
```

## Combining with an export ZIP (avoid double counting)

The export import and Shortcuts use different identities for the same activity: the export
stores hourly step buckets, detected sleep sessions and individual workouts; Shortcuts stores
your windows. If both contain the same sample, the server keeps **both** and it is counted twice.
The cutover keeps the two strictly apart:

1. Let the Watch sync (open the Activity app on the iPhone), then export: Health app → profile →
   *Export All Health Data*.
2. When the export has **finished** (the share sheet appears), note the time and round it **up**
   to the next full minute. That is your `Cutover`, e.g. `2026-12-08T15:43:00+01:00`.
3. Import the ZIP once (`/api/v1/connectors/apple_health/import` or the web UI).
4. Put the same `Cutover` into all three shortcuts, then turn the automations on **promptly**.
   The filters, not the start date of the automations, decide what is sent, but each recipe
   reads only a limited window (see [What the recipes cover](#what-the-recipes-cover)), so
   turning them on late can leave a gap.

Health saves a sample when it **ends**, so the export cannot contain anything that ends after
`Cutover`. The shortcuts filter steps by their **start**, and sleep and workouts by their
**end**; each only after `Cutover`. Per metric:

| Metric | From the export | From Shortcuts | At the seam |
|---|---|---|---|
| Steps | samples recorded before the export | samples that **start** after `Cutover`; on the cutover day the window is `Cutover`–midnight | a step sample that was still open at the cutover minute is in neither (a few steps) |
| Sleep | segments that ended before the export | segments that **end** after `Cutover`; the first window's lower bound is the later of 12:00 yesterday and `Cutover`, so a late first run does not pick up the sleep in between | a night in progress is split between the export and the first window, never doubled, when that window reaches back to `Cutover`; after a late first run, the segments ending between `Cutover` and the window's start are in neither source |
| Workouts | workouts saved before the export | workouts that **end** after `Cutover` and whose start is still within the 2-day lookback when the automation runs | a workout running during the export reaches Shortcuts only if it ends strictly after the rounded `Cutover` and meets that lookback; one that ends after the export but at or before the rounded `Cutover` can be in neither source |

### What the recipes cover

The tables above describe which samples a recipe accepts. What an automation actually reads on a
given run is narrower:

- **Steps** read two windows, yesterday and today, and filter by the sample's **start**. Steps
  from earlier days are never sent. If the first run is two or more days after the cutover day,
  the part of the cutover day after `Cutover` is missed, and so is every day in between except
  yesterday and today. Example: with a cutover on March 29 and a first steps run on March 31,
  the recipe reads March 30 and 31. March 30 is sent, but the post-cutover part of March 29
  (`Cutover` to midnight) is not.
- **Sleep** reads one noon-to-noon window, the one that ends at 12:00 on the day the automation
  runs. Nights before that window are not sent.
- **Workouts** are filtered by **start** within the last 2 days (and by end after `Cutover`). A
  workout older than that is not sent. A workout that was still running during the export reaches
  Shortcuts only if it also meets that 2-day lookback when the automation runs.

So turn the automations on soon after the export, and import the ZIP before they start. Activity
in the export stays in your totals. Activity after `Cutover` that falls outside these windows is
never sent by Shortcuts, so it is missing. This also applies to
activity that was missing from the original export (for example, steps that had not yet synced
from the Watch): once its recipe window has passed, Shortcuts does not send it either.

Anything that reaches the iPhone late (a Watch sync after the export, a workout entered by hand
for an earlier date) and ends before `Cutover` is in neither source. Nothing is counted twice.

Do not import a newer full export afterwards: it contains the Shortcuts period again. Back up the
`statquest-data` volume before any import, so a mistaken import can be undone by restoring it
(restoring also rolls back everything recorded after the backup).

### If a day was counted twice anyway

A range delete exists: `DELETE /api/v1/connectors/apple_health/events` removes stored Apple Health
rows by local day, kinds and origin, see the
[API reference](../connectors/apple_health.md#delete-a-date-range). It is a blunt tool.

**It removes every Apple Health row of the selected kinds, days and origin: export rows and
Shortcuts rows alike.** Export-only data (for example a workout Shortcuts never sent) may not be
recoverable afterwards without a backup or the original export. Back up the `statquest-data`
volume first. There is **no guided double-count repair yet**: do not combine a delete with a
re-import unless you understand exactly which rows you delete and that the data you import covers
them. Do not delete the database to start over: it also holds your manual entries and every other
connector's history and sync state.

For a Shortcuts **aggregate** (steps, sleep) there is a safer, reversible alternative: send the
**same window** again with `"value": 0`. Because the window identity matches, the server replaces
the Shortcuts total with 0 and the export's data for that day remains. Sending the real value for
the same window restores it. Use exactly the same instants as the original (the offset may be
written differently; the instant must match). Workouts sent by Shortcuts cannot be neutralized
this way: a workout with a different value is a new event.

## Checking it works

In the Mac app, **Health → Latest measurements** lists the newest steps, sleep and workout
times; anything older than two days is highlighted. **Settings → Data sources** shows the
Apple Health row; once data has arrived, look there for the **latest measurement** time. Only
when the app has no measurement time does the row show how many events the server holds, or
that nothing has been received yet. If the time does not move, run the shortcut by hand and look
at its response.
