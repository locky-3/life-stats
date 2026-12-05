# Spotify

Statquest polls recently played tracks every 30 minutes. Each play becomes a
`music_listen` event in minutes. This uses the full track length, so it remains
an estimate when you skip or replay part of a track. The connector skips
local-file plays without a Spotify track ID and continues through your history.

## Set up

1. Create a Web API app in the [Spotify Developer Dashboard](https://developer.spotify.com/dashboard).
   Register `http://127.0.0.1:8765/callback` as its redirect URI. For another port,
   register that exact URI and pass `--port PORT` to the helper.
2. In your Statquest `.env`, set `STATQUEST_SPOTIFY_CLIENT_ID` and
   `STATQUEST_SPOTIFY_CLIENT_SECRET` from the dashboard.
3. On the machine running your browser, run this from the repository root.
   Sign in and grant `user-read-recently-played` when prompted.

   ```sh
   uv run --directory backend --env-file ../.env python -m statquest.connectors.spotify.authorize
   ```

4. Copy the printed `STATQUEST_SPOTIFY_REFRESH_TOKEN=…` line into the server's
   `.env`. Include `spotify` if you use `STATQUEST_CONNECTORS`. Restart Statquest
   and sync Spotify from the Connectors page.

The 30-minute schedule reduces the risk of missing plays in Spotify's 50-play
window. Set `STATQUEST_SPOTIFY_INTERVAL_MINUTES` to poll more often for busy
accounts. Outages can leave gaps if playback exceeds that window.

## Privacy and troubleshooting

Statquest stores track and artist names, Spotify track IDs, and timestamps in
its local database. The helper uses a loopback callback and prints the refresh
token to your terminal. Keep the token and client secret private.

For authorization errors, check the exact redirect URI and your account's Web
API access. Rerun the helper when the refresh token expires and replace it in
`.env`. For HTTP 429, wait for the retry interval before triggering another sync.

[Spotify redirect URIs](https://developer.spotify.com/documentation/web-api/concepts/redirect_uri) ·
[Recently played endpoint](https://developer.spotify.com/documentation/web-api/reference/get-recently-played) ·
[Refresh token expiry](https://developer.spotify.com/documentation/web-api/tutorials/refreshing-tokens)
