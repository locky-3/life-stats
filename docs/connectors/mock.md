# Demo Data

The mock connector creates up to 90 days of fictional Statquest history, then refreshes the current
day every 15 minutes. It covers every built-in metric, including steps, workouts, sleep, heart rate,
HRV, coding, commits, pull requests, learning, focus, music, mood, and indoor air quality.

The demo follows local workdays and weekends, fitness progress, brief illnesses, coding streaks,
and occasional short nights. Sleep is recorded overnight and counts toward the day you wake.
The sample history includes well-rested days and short nights so the shipped rules have examples
of both.

No credentials are required. Set `STATQUEST_DEMO=true` to enable the demo or
`STATQUEST_DEMO=false` to disable it. The default `auto` enables it when there are no other
configured data sources. Set `STATQUEST_TIMEZONE` to control local times and
`STATQUEST_MOCK_INTERVAL_MINUTES` to change the refresh interval.

The connector generates data locally and makes no network requests. Fictional measurements are
stored in your local database. Repeated pulls use the same event IDs. If you see fewer events for
today, check the configured timezone and wait until more of the day has elapsed.
