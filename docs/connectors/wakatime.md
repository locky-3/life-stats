# WakaTime and Wakapi

Statquest imports daily coding summaries as `coding_time` in minutes. It records one total per
calendar day and language using `STATQUEST_TIMEZONE`. The event includes a project name when
the summary identifies one for that language or the day has a single project.

## Set up WakaTime

1. Sign in to WakaTime and open [OAuth Applications](https://wakatime.com/oauth).
2. Generate or copy your personal OAuth token. If selecting scopes, grant access to summaries
   (`read_summaries`).
3. Store the token in the Statquest server's `.env` as `STATQUEST_WAKATIME_API_KEY`. Statquest
   sends WakaTime personal tokens beginning with `waka_tok_` as Bearer credentials.

WakaTime's editor key is for sending activity. Use the personal OAuth token to read summaries.
[WakaTime authentication](https://wakatime.com/developers#authentication)

## Set up Wakapi

1. Sign in to your Wakapi server and copy the personal API key from your account settings.
2. Set `STATQUEST_WAKATIME_API_KEY` to that key. Statquest sends the key using Basic authentication.
3. Set `STATQUEST_WAKATIME_BASE_URL` to the server's WakaTime-compatible API prefix, such as
   `https://wakapi.example.com/api/compat/wakatime/v1`. The default is
   `https://wakatime.com/api/v1`.

[Wakapi WakaTime-compatible API](https://github.com/muety/wakapi/wiki/How-to-migrate-from-wakapi.dev-to-self-hosted)

For either provider, include `wakatime` if you use the `STATQUEST_CONNECTORS` allowlist, then
restart Statquest and sync from the Connectors page. The first pull requests up to 90 days of
summaries. Later pulls start one local calendar day before the last successful sync, within
the same 90-day limit. Change the hourly schedule with `STATQUEST_WAKATIME_INTERVAL_MINUTES`.

Hosted WakaTime advertises one week of dashboard history on the Free plan. If the summaries
API denies an older date range, Statquest retries with smaller windows and imports the recent
history it can access. [WakaTime pricing](https://wakatime.com/pricing)

## Privacy and troubleshooting

Statquest sends the credential and requested dates to the configured provider. It stores derived
language totals and available project names locally. Keep `STATQUEST_WAKATIME_API_KEY` in the
server's environment and use an HTTPS base URL for remote servers.

If authentication fails, verify your OAuth token or Wakapi key and the configured API prefix.
If you see less history than expected, check the available history on your provider's dashboard
and confirm that Statquest and the provider use the intended timezone. After a rate-limit error,
wait for the retry time shown in the sync error.

If a language disappears from a revised upstream summary, Statquest retains its previously imported
total for that day.
