# Demo Data

The mock connector creates up to 90 days of fictional Statquest history, then refreshes the current
day and fills gaps since the last successful sync. It runs every 15 minutes and covers every
built-in metric, including steps, workouts, sleep, heart rate,
HRV, coding, commits, pull requests, learning, focus, music, mood, and indoor air quality.

The demo follows local workdays and weekends, fitness progress, brief illnesses, coding streaks,
and occasional clusters of short nights and great days. Sleep counts toward the day you wake.
The demo shows a short sleep ending at local midnight and a workout of at least 30 minutes
yesterday. These activate the shipped sleep debuff and workout buff from the start of the day.
When the day rolls over, its sleep entry returns to the seeded historical pattern.

No credentials are required. Set `STATQUEST_DEMO=true` to enable the demo or
`STATQUEST_DEMO=false` to disable it. The default `auto` enables it when there are no other
configured data sources. Set `STATQUEST_TIMEZONE` to control local times and
`STATQUEST_MOCK_INTERVAL_MINUTES` to change the refresh interval.

The connector generates data locally and makes no network requests. Fictional measurements are
stored in your local database. Repeated pulls use the same event IDs. If you see fewer events for
today, check the configured timezone and wait until more of the day has elapsed.
