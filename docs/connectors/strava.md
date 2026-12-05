# Strava

Statquest polls activities hourly and records `workout` (moving minutes),
`distance` (meters), and `active_energy` (kcal) when an activity summary includes
calories. Strava's documented summary format generally omits calories, so many
syncs will contain only workout and distance events.

## Set up

1. Create an app in [Strava API settings](https://www.strava.com/settings/api).
   Set its Authorization Callback Domain to `127.0.0.1`.
2. In your Statquest `.env`, set `STATQUEST_STRAVA_CLIENT_ID` and
   `STATQUEST_STRAVA_CLIENT_SECRET` from the app settings.
3. On the machine running your browser, run this from the repository root.
   Grant `activity:read_all`, which includes private activities.

   ```sh
   uv run --directory backend --env-file ../.env python -m statquest.connectors.strava.authorize
   ```

4. Copy the printed `STATQUEST_STRAVA_REFRESH_TOKEN=…` line into the server's
   `.env`. Include `strava` if you use `STATQUEST_CONNECTORS`. Restart Statquest
   and sync Strava from the Connectors page.

The helper listens on `127.0.0.1:8765`. Pass `--port PORT` if that port is in
use. The first sync looks back up to 90 days. Later syncs replay a 24-hour
window to pick up late uploads without duplicating activity IDs. Set
`STATQUEST_STRAVA_INTERVAL_MINUTES` to change the hourly schedule. If a
quota is reached partway through pagination, Statquest resumes saved progress
after the quota resets. The Connectors page shows the retry time after HTTP 429.

## Privacy and troubleshooting

Workout events contain the sport and distance along with the normalized
timestamps and duration. Statquest discards activity names, maps, and GPS data.

Strava can rotate the refresh token during exchange. Statquest keeps it in
memory and saves it in local connector state when a pull succeeds. Treat the
DuckDB file and its backups as credential-bearing. If the process stops after
rotation and before a successful pull, authorize again and update `.env` with
the new refresh token. The same setup recovers revoked authorization.

[Strava authentication](https://developers.strava.com/docs/authentication/) ·
[Activity API](https://developers.strava.com/docs/reference/#api-Activities-getLoggedInAthleteActivities) ·
[Rate limits](https://developers.strava.com/docs/rate-limits/)
