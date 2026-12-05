# Decision 0003: ws-core proposals (2026-12-05)

1. **Composite event cursor** (`ws-core-event-cursor`): accepted. `EventsPage.next_cursor: str | None` (opaque;
   encodes ts, source, source_event_id) plus a `cursor` query param on `GET /events`; `next_before` is kept. The change is
   additive, so the frontend can adopt it at rebase (it must use `next_cursor` for paging). Contract files updated on `main`.
2. **Demo auto mode and passive connectors** (`ws-core-demo-enablement`): accepted as proposed. A fresh install with
   only connectors that have no required config (manual, webhook, apple_health) stays in demo mode. CONTRACTS §4 updated.
