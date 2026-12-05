# Review: ws-core by orchestrator (Claude Opus 5.5)

Reviewed head: `231ac23`. Focus: security-sensitive paths, event-loop/lock interaction, contract fit.

## Checks
Author reports ruff/format/mypy/pytest (53)/gitleaks green; the cross-provider reviewer re-runs them independently.

## Verified OK
- Push auth: token checked before connector lookup, `hmac.compare_digest`, 503 when unset, 401 + `WWW-Authenticate`,
  5 MB limit enforced while streaming (`api/data.py` push).
- Static SPA: resolved path must stay under root (`relative_to`), `..`/backslash rejected, `/api` excluded (`api/static.py`).
- Import: streamed to `data_dir/tmp` with the limit enforced during streaming; the multipart overhead is capped.
- DB access from async code is consistently offloaded (`asyncio.to_thread`/`anyio.to_thread`); sync FastAPI routes run in
  the threadpool. So the RLock held by a recompute (worker thread) does not freeze the event loop.
- `NullGameService` fallback + `GameRuntime.last_recompute_at`.

## Findings
### Required
1. Implement **decision 0003** (now on `main`): `EventsPage.next_cursor` + `cursor` query param with lossless
   `(ts, source, source_event_id)` ordering, and demo auto-mode as specified in CONTRACTS §4. Rebase on `main` first.
### Minor (suggestions)
2. `RecomputeDebouncer._run` logs `"Scheduled game recompute failed"` without the exception type, which makes failures
   hard to debug. Log `type(exc).__name__` + a redacted message.
3. `GET /connectors` calls `storage.connector_state` once per connector: N small connections. Fine for ~10 connectors;
   a single query would be cleaner.

VERDICT: REQUEST_CHANGES
1. Rebase on `main` and implement decision 0003 (events cursor + demo auto-mode) with tests.

---
## Round 2 (head `edd8bb4`, rebased on main by the orchestrator)
Re-ran it myself after the rebase: ruff ✅, format ✅, mypy ✅, pytest 86 passed ✅, gitleaks ✅.
Decision 0003 verified: `EventsPage.next_cursor` (urlsafe base64 key), `test_events_cursor_pages_through_timestamp_ties`,
`test_events_cursor_rejects_malformed_values`, and the demo matrix tests (`test_demo_auto_real_sources`,
`test_passive_webhook_does_not_disable_demo_until_configured`). Required item 1 is resolved.

VERDICT: APPROVE
