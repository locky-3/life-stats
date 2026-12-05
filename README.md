# Statquest

> Your real life as an RPG character sheet. Self-hosted, local-first, bring your own API keys.

Statquest pulls the numbers your life already produces (steps, sleep, workouts, commits, coding time,
music, indoor air, mood) and turns them into a character: five attributes from 0 to 100, XP and levels,
buffs and debuffs ("Sleep Deprived: INT ×0.8"), daily quests, streaks and achievements. Every number can
explain itself ("Why is my VIT 72?"), and every rule lives in one YAML file you can edit.

It runs as a single container on your own machine. No account, no cloud, no telemetry.

![Character sheet: level, XP bar, five attribute cards with buffs and debuffs](docs/images/character-sheet.png)

| Stat breakdown | History | Quests |
|---|---|---|
| ![Why is my VIT 98? Inputs, weights and plain-language reasons](docs/images/stat-breakdown.png) | ![Attributes over time with buff and debuff days](docs/images/history.png) | ![Today's quests and their progress](docs/images/quests.png) |
| **Connectors** | **Rules editor** | |
| ![Connector status, sync, push URLs, Apple Health upload and manual entry](docs/images/connectors.png) | ![YAML rules editor with validation](docs/images/rules.png) | |

<sub>Screenshots of demo mode, captured by `make screenshots`.</sub>

## Quickstart (2 minutes)

You need Docker with Compose v2.24.4 or newer (Docker Desktop, Colima, OrbStack or plain Docker Engine).

```bash
git clone https://github.com/locky-3/life-stats.git statquest
cd statquest
docker compose up --build
```

Open **http://localhost:8080**. Without a `.env` file Statquest starts in **demo mode**: it generates 90
days of fictional history so you can look around, and the header shows a *Demo mode* badge.

```bash
make up        # same, in the background, returns once the app is healthy
make logs      # follow the logs
make down      # stop (your data volume stays)
make reset     # stop and delete the data volume
```

The app listens on `127.0.0.1` only. Read [docs/security.md](docs/security.md) before exposing it to your
network (for example for iOS Shortcuts).

## Bring your own keys

1. Copy the template: `cp .env.example .env`. It lists every setting, with secrets left blank.
2. Fill in only the connectors you use. A connector switches on once all its required fields are set.
3. `docker compose up -d` (or `make up`) to restart with the new settings.

As soon as one real source is configured, demo mode turns off (`STATQUEST_DEMO=auto`). Demo events that were
already generated stay in the database; run `make reset` first if you want a clean start (this also resets
your edited `rules.yaml` to the shipped defaults).

| Connector | Mode | What it adds | You need | Setup |
|---|---|---|---|---|
| Demo data (`mock`) | pull | 90 days of every metric | nothing | [mock](docs/connectors/mock.md) |
| Manual entry (`manual`) | push | anything, typed in the UI | nothing (always on) | [manual](docs/connectors/manual.md) |
| Webhook (`webhook`) | push | any metric from scripts and devices | `STATQUEST_WEBHOOK_TOKEN` | [webhook](docs/connectors/webhook.md) |
| GitHub (`github`) | pull | commits, pull requests | `STATQUEST_GITHUB_TOKEN`, `STATQUEST_GITHUB_USERNAME` | [github](docs/connectors/github.md) |
| WakaTime / Wakapi (`wakatime`) | pull | coding time per language | `STATQUEST_WAKATIME_API_KEY` (+ `_BASE_URL` for Wakapi) | [wakatime](docs/connectors/wakatime.md) |
| Spotify (`spotify`) | pull | listening time | client id/secret + refresh token (helper script) | [spotify](docs/connectors/spotify.md) |
| Strava (`strava`) | pull | workouts, distance, energy | client id/secret + refresh token (helper script) | [strava](docs/connectors/strava.md) |
| Apple Health (`apple_health`) | push | steps, sleep, workouts, HR, HRV, energy | an `export.zip` upload, or `STATQUEST_WEBHOOK_TOKEN` for iOS Shortcuts | [apple_health](docs/connectors/apple_health.md) |
| MQTT (`mqtt`) | stream | CO₂, temperature, humidity | `STATQUEST_MQTT_HOST`, `STATQUEST_MQTT_TOPICS` | [mqtt](docs/connectors/mqtt.md) |

Notes:

* **WakaTime** takes two kinds of credential in the same variable: for hosted WakaTime a personal OAuth token
  (`waka_tok_…`, sent as a Bearer token); for Wakapi or another self-hosted server your API key (sent with
  Basic auth) plus `STATQUEST_WAKATIME_BASE_URL`.
* **Push endpoints** (`webhook`, `apple_health` via Shortcuts) require `Authorization: Bearer $STATQUEST_WEBHOOK_TOKEN`.
  Without a token they answer 503. Generate one with `openssl rand -hex 32`.
* **MQTT**: `docker compose --profile mqtt up` also starts a local Mosquitto broker; set
  `STATQUEST_MQTT_HOST=mosquitto`. Its minimal config allows anonymous clients on `127.0.0.1` only. Read the
  caveat in [`docker-compose.yml`](docker-compose.yml) before letting LAN devices publish.
* `STATQUEST_CONNECTORS=github,manual` limits which configured connectors run. `STATQUEST_<ID>_INTERVAL_MINUTES`
  changes a pull connector's polling interval.
* Core settings (timezone, character name, log level, upload limit, …) are documented at the top of
  [`.env.example`](.env.example). Set `STATQUEST_TIMEZONE` (e.g. `Europe/Warsaw`) so days roll over at your
  local midnight.

Want a source that isn't listed? A connector is one folder and one class: see [CONNECTORS.md](CONNECTORS.md).

## Make it yours: `rules.yaml`

Everything game-like is data. On first start the shipped [`config/rules.yaml`](config/rules.yaml) is copied
to the data volume, and from then on you edit **your** copy on the **Rules** page (validate, then save; saving
recomputes your whole history) or at `/data/rules.yaml` in the volume. Invalid rules are rejected with errors
that point at the exact spot, like `stats[2].inputs[0].target: must be > 0`. The YAML is loaded safely and
conditions are structured objects, never code.

```yaml
buffs:
  - id: sleep_deprived
    name: Sleep Deprived
    kind: debuff
    when: {metric: sleep, op: "<", value: 360}           # minutes, the night that ended today
    effects: [{stat: INT, multiplier: 0.8}, {stat: FOCUS, multiplier: 0.9}]
    reason: "Slept {value_hm} (< {target_hm})"
quests:
  - {id: walk_8k, title: "Walk 8,000 steps", metric: steps, op: ">=", target: 8000, xp: 50, stat: STR}
```

The [rules cookbook](docs/rules.md) shows how to add a stat, track a `custom.*` metric, build debuffs from
yesterday's data, combine conditions, and write every kind of achievement. The full schema is in
[CONTRACTS.md §7](CONTRACTS.md#7-rules-yaml-configrulesyaml-schema-version-1).

## How it works

```mermaid
flowchart LR
  subgraph sources[Your data]
    direction TB
    pull["Pull: GitHub, WakaTime,<br/>Spotify, Strava, demo"]
    push["Push: webhook, iOS Shortcuts,<br/>Apple Health export, manual entry"]
    stream["Stream: MQTT sensors"]
  end

  subgraph app[One container, one process]
    direction TB
    sched["Scheduler<br/>(APScheduler)"]
    conn["Connectors<br/>→ normalized Events"]
    ingest["Ingestion<br/>validate + upsert"]
    raw[("raw_events<br/>DuckDB")]
    dbt["dbt-duckdb<br/>stg_events → daily_metrics"]
    rules["Rules engine<br/>(your rules.yaml)"]
    game[("game_* tables")]
    api["FastAPI /api/v1"]
    spa["React SPA"]
  end

  pull --> conn
  stream --> conn
  push -->|"POST /push (Bearer token)<br/>POST /import, /manual-entries"| api
  api --> conn
  sched -->|"poll + debounced recompute"| conn
  conn --> ingest --> raw --> dbt --> rules --> game
  game --> api --> spa
```

* **Connectors** only produce normalized `Event`s (`kind`, `value`, `unit`, timestamps). They never touch the
  database.
* **Core** is the only writer of raw data. Re-syncs are idempotent: every event has a stable id.
* **Engine** recomputes everything from scratch (dbt for daily aggregates, a typed Python evaluator for the
  rules), so changing a rule re-scores your whole history and there are no migrations of derived data.
  A year of data recomputes in a couple of seconds.
* **One DuckDB file** in the `/data` volume holds everything. Back it up by copying the volume.

Design decisions are recorded in [docs/ADR](docs/ADR/0001-architecture-baseline.md); the interfaces between
the parts are pinned in [CONTRACTS.md](CONTRACTS.md).

## Privacy

* **Local-first.** Your data lives in one DuckDB file on your machine (the `statquest-data` Docker volume).
  Nothing is uploaded anywhere.
* **No telemetry.** No analytics, no external fonts or CDNs; the UI is served from the container. dbt's
  anonymous usage stats are off.
* **Outbound requests** go only to the APIs of connectors *you* configure (GitHub, WakaTime, Spotify, Strava)
  and your MQTT broker. The default demo with no real connectors configured makes no outbound requests.
* **Secrets** come only from `.env`, are never logged, never returned by the API (the UI only shows whether a
  key is set) and are redacted from error messages.

## Security in one paragraph

The UI and API have no login, so the port is bound to `127.0.0.1`. The API guards browser requests that change data
against cross-site request forgery. Push endpoints use a bearer token checked in constant time and can
receive data from your phone. Exposing them beyond localhost is covered in
[docs/security.md](docs/security.md), including a reverse-proxy setup that exposes only the push path over HTTPS.

## Development

```bash
make install     # uv sync (Python 3.12, fetched by uv) + npm ci for frontend/ and e2e/
make dev         # API on :8000 with reload + Vite on :5173 (proxies /api), open http://localhost:5173
make test        # backend pytest, scripts tests, frontend vitest
make lint        # ruff, mypy --strict, eslint, tsc, .env.example check, gitleaks
make e2e         # docker compose up + Playwright against http://localhost:8080
make env         # regenerate .env.example after changing a connector's config_fields
make help        # everything else
```

The frontend also runs without a backend: `cd frontend && npm run dev:mock`. See
[docs/development.md](docs/development.md) for the toolchain, tests, CI and how to work on each part.

## Project layout

```
backend/
  statquest/contracts.py     Event, metric kinds, Connector base class, GameService protocol
  statquest/core/            settings, connector registry, ingestion, scheduler, storage
  statquest/api/             FastAPI routers (/api/v1) and the SPA mount
  statquest/connectors/<id>/ one folder per data source
  statquest/engine/          rules schema, evaluator, explanations, GameService
  dbt/                       dbt project: raw_events → stg_events → daily_metrics
  tests/                     pytest (no network: respx, fixtures, fakes)
frontend/                    React + Vite + TypeScript + Tailwind SPA
config/rules.yaml            shipped default rules
e2e/                         Playwright tests against the running container
scripts/                     repo tooling (.env.example generator)
docs/                        connectors, rules cookbook, security, development, ADRs
.agents/                     how this repo was built (see below)
Dockerfile, docker-compose.yml, Makefile, .github/workflows/ci.yml
```

## Known limitations

* **Apple Health imports** stream the XML but hand all aggregated events to the app in one batch, so a
  multi-year export holds them in memory while importing (hourly buckets keep this bounded). Batched imports
  are planned.
* **Strava** rotates refresh tokens. The newest one is stored after the next successful pull; if the app stops
  in between, rerun the authorize helper ([docs/connectors/strava.md](docs/connectors/strava.md)).
* **Demo data stays** in the database when you switch to real sources (see *Bring your own keys*). A demo left
  running for weeks also slowly over-reports workouts (a guaranteed recent workout is re-added on every sync).
* **Single user, single process.** One DuckDB file and no login, by design.

## How this repo was built

Statquest was built by a team of AI coding agents working in parallel. An orchestrator fixed the interfaces up
front ([CONTRACTS.md](CONTRACTS.md)); six workstreams (core, engine, two connector teams, frontend, devops/docs)
each built in their own git worktree and branch, were reviewed by a second agent from a different model
provider, and were merged one at a time behind the same checks CI runs. The briefs, reports, reviews,
proposals and decisions are kept in [`.agents/`](.agents/): start with
[`.agents/STATUS.md`](.agents/STATUS.md) and [`.agents/decisions/`](.agents/decisions/).

## License

[MIT](LICENSE)
