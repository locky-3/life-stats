# Statquest for macOS

A native SwiftUI app that shows your GitHub, Spotify and Apple Health activity from the
local Statquest server. It is a read-only window onto the same server the web UI uses: the
server keeps the database, the connector settings and every credential. The app never sees
a token and only talks to a server on this Mac.

## Requirements

- macOS 14 (Sonoma) or later.
- Apple's Command Line Tools with Swift 6 (`xcode-select --install`). Xcode is not needed.
- The Statquest server running locally, usually through Docker Desktop or Colima
  (see the main [README](../../README.md)).

## Build and install

```bash
cd macos
./build-app.sh                       # builds dist/Statquest.app (release, ad-hoc signed)
cp -R dist/Statquest.app /Applications/
```

The script compiles the release binary, generates the icon, writes the bundle and signs it
ad hoc for local use. The bundle is not notarized; because you built it yourself it opens
from Finder without a Gatekeeper prompt. To share it with another Mac, build it there.

## Start the server

From the repository root:

```bash
docker compose up -d                 # http://127.0.0.1:8080
```

Then open Statquest from Finder or Launchpad. The sidebar footer shows the connection; the
app reloads on launch, every five minutes, and on ⌘R.

Without a `.env` the server runs in **demo mode** and every page shows synthetic data with an
orange *Demo data* badge. Demo data never replaces your own data: as soon as GitHub or
Spotify is enabled, or the server holds events of that source (also after you left it out of
`STATQUEST_CONNECTORS` or forced `STATQUEST_DEMO=true`), or Apple Health receives data, that page
shows your own data. The synthetic GitHub profile appears only when GitHub has neither settings
nor stored activity.

## Connect sources

Credentials go into the server's `.env`, never into the app. Restart the server after editing it
(`docker compose up -d` again).

| Source | Server settings | Notes |
|---|---|---|
| GitHub | `STATQUEST_GITHUB_USERNAME`, `STATQUEST_GITHUB_TOKEN` | Profile, repositories and the contribution calendar come from the GitHub API through the server; commits and pull requests from the regular import. See [github.md](../connectors/github.md). |
| Spotify | `STATQUEST_SPOTIFY_CLIENT_ID`, `_CLIENT_SECRET`, `_REFRESH_TOKEN` | Listening history starts with the plays available at the first sync. See [spotify.md](../connectors/spotify.md). |
| Apple Health | `STATQUEST_WEBHOOK_TOKEN` | Data is pushed from iPhone with Shortcuts: [apple-health-shortcuts.md](apple-health-shortcuts.md). |

**Settings → Data sources** shows each connector's state, last sync and last error. *Sync now*
(GitHub, Spotify) asks the server for an import, waits until the sync history reports that run
as finished (or failed), and then reloads, so the numbers you see include the new data.

1. **Start.** The app sends `POST /connectors/{id}/sync`. The server queues a run, or joins one
   that is already running for that connector, and answers HTTP 202 with that run's id. If the app does not get a usable answer (an error status, an
   answer it cannot decode, or no complete answer within 15 s), it cannot confirm whether a sync
   started: the server may have queued the run before its answer was lost. The app shows the
   request's error, releases the button at once, and neither polls the history nor reloads. Check
   the connector's last sync later, or reload with ⌘R.
2. **Wait.** Once the run id is decoded, a three-minute budget starts, measured as elapsed time on
   a monotonic clock. The app reads the sync history at once and then after pauses of 2 s, at most
   90 reads in total; the last pause is shortened to end at the deadline, and no read starts after
   it. Each read may take at most 15 s and never more than the time left, so a read still running
   at three minutes is cut off, even when the server keeps sending data slowly. A read that fails
   (an error status, an unreadable answer, a timeout) says nothing about the run: the app tries
   again at the next poll, within the same budget.
3. **Outcome.** If a read within the budget shows the run as finished or failed, the app shows
   that result, releases the button and then reloads; the reload continues in the background and
   the new numbers appear when it completes. If no read within the budget shows a finished or
   failed run (it is still running, every read failed, or a result arrived only after the
   deadline), the app says the result is not confirmed yet, releases the button and does not
   reload; reload later with ⌘R.

The button is therefore busy at most three minutes after the run id is decoded, and at most
3 min 15 s after you pressed it (the start request also gives up after 15 s). Changing the server
address stops the app from waiting for running syncs and discards their results. It does not
cancel a run the server has already accepted: the server keeps running it. A sync is always sent
to the server that was selected when you pressed the button, and one that has not been sent yet
when you switch is never sent.

## What the states mean

| You see | Meaning | What to do |
|---|---|---|
| *Statquest server is not running* | Nothing answers at the server address. | Start Docker/Colima and `docker compose up -d`, then ⌘R. |
| *Demo data* badge | Demo mode, and this source has no data of its own. | Configure the source on the server. |
| *… is not connected* | The connector is disabled or its settings are missing (HTTP 404/409). | Add the settings listed above and restart the server. |
| *No data yet* | Connected, nothing imported or pushed yet. | *Sync now*, or wait for the next scheduled import / phone automation. |
| *Showing stored … history* | The server holds this source's events, but its connector is not enabled, so nothing new is imported and *Sync now* is off. | Enable the connector (settings and `STATQUEST_CONNECTORS`) if you want new data. |
| *GitHub returned incomplete data* | GitHub answered the profile request with errors (`partial: true`). The fields it returned are shown. | Usually temporary; reload later. Check the token's scopes if it persists. |
| *Could not load …* | The server or an upstream service failed (e.g. GitHub returned an error). The message comes from the server. | Check Settings → Data sources and the server log. |

The GitHub profile and the activity import are separate: if the GitHub API refuses the profile
(for example a token without access), commits and pull requests still show.

## Server address

The default is `http://127.0.0.1:8080`, the address `docker-compose.yml` publishes. If you run
the server elsewhere on this Mac (for example `make dev-backend` on port 8000), change it in
**Settings → Statquest server**. Only plain `http://` addresses on `127.0.0.1`, `localhost` or
`[::1]` are accepted; anything else is refused. The app sends no credentials or cookies and
follows no redirects.

## Development

```bash
cd macos
swift build                          # debug build of the app and the library
swift run StatquestKitChecks         # library checks (decoding, routing, state mapping, sync)
swift build -c release               # release build
./build-app.sh                       # bundle
```

`StatquestKitChecks` replaces an XCTest target: XCTest and swift-testing need Xcode, which the
Command Line Tools do not include. It runs every check against JSON fixtures captured from a
demo server and an in-memory transport, prints `ok`/`FAIL` per check and exits non-zero on any
failure.

For the same reason the views avoid the `@State` macro (its plugin ships only with Xcode in the
macOS 27 SDK) and declare `State(wrappedValue:)` properties instead.

Debug builds can render every page to PNG (light and dark) without opening a window, which is
handy to review layout from a terminal:

```bash
swift build && .build/debug/Statquest -renderPages /tmp/statquest-pages -serverAddress http://127.0.0.1:8080
```

`ImageRenderer` cannot draw native controls or scroll views, so buttons show as placeholders
and the contribution calendar is empty in these images.
