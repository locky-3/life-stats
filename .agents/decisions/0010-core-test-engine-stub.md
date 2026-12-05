# 0010 — ws-core API test assumed the engine stub

`tests/api/test_api.py::test_engine_connector_and_token_fallback` (ws-core) relied on `create_game_service`
raising `NotImplementedError` (the pre-engine stub) to exercise the "engine unavailable" → 503 path. With the
real engine (ws-engine fix r1, e281aab) the call succeeds, so the test fails on any branch containing both.

**Decision.** Orchestrator integration fix on `main`, test-only and assertion-preserving: the test now injects
`game_service=NullGameService()` explicitly, so it still covers the 503 path regardless of engine state.
Verified green on main (162) and on feat/ws-engine with the patched test (314 passed).
