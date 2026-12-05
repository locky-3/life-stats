# Security

Statquest is a single-user app that runs on your own machine. This page describes what it protects, what it
deliberately does not, and how to expose the push endpoints to your phone without exposing everything else.

## Threat model

**Assets.** Your personal data (health, sleep, location-free activity, music, coding history) in one DuckDB
file, your API keys in `.env`, and the webhook token.

**Trusted:** you, your machine, and processes running as your user. Anyone who can read the data volume or
`.env` can read everything; Statquest does not encrypt data at rest.

**Not trusted:**

| Threat | Mitigation |
|---|---|
| Other devices on your network reaching the UI/API | Compose binds to `127.0.0.1:8080` only. The UI/API has **no login** by design, so it must not be reachable from other machines (see below). |
| Cross-site request forgery (CSRF) | For API `POST`/`PUT`/`DELETE` requests, the browser origin guard refuses `cross-site` or `same-site` fetch markers and an `Origin` that does not match the `Host`. Connector push POSTs are exempt from the guard and require bearer authentication. The API sends no permissive CORS headers. |
| Someone guessing the push token | `POST /api/v1/connectors/<id>/push` requires `Authorization: Bearer $STATQUEST_WEBHOOK_TOKEN`, compared in constant time. With no token set, push is disabled (503). Use a long random token: `openssl rand -hex 32`. |
| Hostile payloads (webhook JSON, Apple Health exports, rules YAML) | Size limits (5 MB push bodies, `STATQUEST_MAX_UPLOAD_MB` uploads, 200 KB rules), XML parsed with `defusedxml` (no entities, no external references, zip-bomb ratio limits), YAML with `safe_load` plus depth/alias limits, rules conditions are data and never evaluated as code, parameterised SQL only, upload temp files kept inside the data dir. |
| Leaking secrets | Secrets come only from the environment, are never logged, never returned by the API (only `is_set`), and are redacted from stored error messages. |
| A compromised dependency or app bug escalating in the container | Non-root user (uid 10001), read-only root filesystem, `cap_drop: [ALL]`, `no-new-privileges`, writable paths limited to `/data` and a `/tmp` tmpfs. |
| Telemetry / data exfiltration | No analytics, no CDNs. Outbound requests only go to the connector APIs you configure. dbt usage stats are disabled. |

**Out of scope:** multiple users, authentication for the UI, protecting data from someone with access to your
machine or backups.

## Exposing push endpoints for iOS Shortcuts

iOS Shortcuts (Apple Health samples) and scripts on other devices need to reach
`/api/v1/connectors/<id>/push`. **Do not** simply change the port binding to `0.0.0.0:8080`: that exposes the
whole UI and API, without a login, to everyone on the network (they could read your data, change your rules
and upload imports).

Instead, expose **only the push path**, over HTTPS, through a reverse proxy. Keep Statquest on
`127.0.0.1:8080`.

### Option A: a private network (recommended)

Use a mesh VPN such as Tailscale or WireGuard so only your own devices can reach the machine at all, and put the
reverse proxy below on the VPN interface. Nothing is exposed to the LAN or the internet.

### Option B: a reverse proxy that forwards only push requests

Example with [Caddy](https://caddyserver.com/) running on the same host (`tls internal` issues a local
certificate; install Caddy's root certificate on your phone, or use a real domain and certificate instead):

```caddyfile
statquest.home.arpa {
	tls internal

	@push {
		method POST
		path_regexp ^/api/v1/connectors/[a-z][a-z0-9_]{1,31}/push$
	}
	handle @push {
		request_body {
			max_size 5MB
		}
		reverse_proxy 127.0.0.1:8080
	}

	# Everything else (the UI, the rest of the API) is not reachable through the proxy.
	respond 404
}
```

Then, in the shortcut, send `POST https://statquest.home.arpa/api/v1/connectors/apple_health/push` with the
header `Authorization: Bearer <your token>` (see [docs/connectors/apple_health.md](connectors/apple_health.md)).

Checklist:

* `STATQUEST_WEBHOOK_TOKEN` is at least 32 random bytes and is only in `.env` and the shortcut.
* HTTPS everywhere outside the machine: the bearer token is a password.
* Only `POST …/push` is forwarded. Uploads (`/import`), manual entries, rules and the UI stay local.
* Do not port-forward it to the internet unless you need to; if you do, add rate limiting at the proxy.
* Rotate the token (edit `.env`, `docker compose up -d`) if a device is lost.

## MQTT

The optional `mosquitto` service (`docker compose --profile mqtt up`) uses a minimal config that **allows
anonymous clients**. That is acceptable only because its port is bound to `127.0.0.1` and Statquest reaches it
over the private compose network. Before letting ESP32/ESPHome devices on your LAN publish, switch to
`allow_anonymous false` with a `password_file` (and preferably TLS on 8883), set `STATQUEST_MQTT_USERNAME` /
`STATQUEST_MQTT_PASSWORD`, and only then publish the port beyond localhost. See
[docs/connectors/mqtt.md](connectors/mqtt.md).

## Your files

* `.env` holds your API keys. It is git-ignored and Docker-ignored; keep it private (`chmod 600 .env`).
* The `statquest-data` volume holds your data and your rules. Backups of it contain all of your personal data.
* The unconfigured default demo generates fictional data locally with no outbound requests. Forcing demo mode can also run any real connectors you configure.

## Reporting a vulnerability

Please use GitHub's private vulnerability reporting (Security → Report a vulnerability) on the repository
rather than a public issue.
