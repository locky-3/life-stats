# Decision 0007: ws-connectors-b proposals (2026-12-05), both deferred to post-v1

1. **Batched file imports** (`ws-connectors-b-apple-health-batch-import`): deferred. The connector already streams the XML
   and aggregates dense samples hourly per source, so memory is bounded by roughly days×24×kinds×sources (≈ hundreds of
   thousands of events for multi-year exports), and core now bulk-upserts (ws-core fix r1). A batched/atomic import API needs
   new core transaction/progress semantics and a protocol change mid-review; not worth the risk for v1. Follow-up: README
   "Known limitations" + a backlog item. The reviewer should check peak memory on a large synthetic export.
2. **Rotated OAuth credentials** (`ws-connectors-b-rotating-credentials`): deferred. Today the newest Strava refresh token
   is persisted in `state` on the next successful pull; it is only lost if the process exits between a rotation and a
   successful pull. Recovery: rerun the authorize helper. It must be documented in `docs/connectors/strava.md`
   (troubleshooting). A core-owned credential store is a post-v1 candidate.
