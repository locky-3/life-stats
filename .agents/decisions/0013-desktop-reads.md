# 0013 — Read source metrics and GitHub profiles through the local API

The macOS client reads source-scoped daily metrics from raw events using the same local dates and
metric day anchors as the dashboard. The source filter lets the client show each provider's activity
as soon as an import completes. Existing dashboard calls continue to use the engine's aggregates.

GitHub profile and contribution data come from an on-demand GraphQL read with the server's
credential. The client can request a bounded avatar through the server using the profile's numeric
ID. The profile and avatar reads run independently of event sync, so a failed read leaves existing
activity and sync history available. HTTPX and httpcore logs use warning level or above to keep
provider response traces out of application logs.

See [the desktop API contract](../../CONTRACTS.md#11-desktop-reads-macos-client).
