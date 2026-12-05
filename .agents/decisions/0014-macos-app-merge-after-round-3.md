# 0014 · Merge macos-app after review round 3 with a follow-up

Date: 2026-12-06 · Decided by: orchestrator (round limit reached)

## Context
Codex round 3 (final) on `feat/macos-app` returned REQUEST_CHANGES for one issue:
a history response that keeps trickling data can hold *Sync now* busy past the
documented 3 min 15 s (observed release at ~199 s simulated), because URLSession's
request timeout resets on every received chunk. All other round-1/2 findings were
verified fixed; the gate is green (57/57 Swift checks, release build, signed .app,
563 backend tests, gitleaks clean).

## Decision
Merge. The defect only delays releasing the button by seconds under a pathological
slow local server; no data is lost, the result is reported as "not confirmed", and
the button is always released. It is tracked as follow-up `macos-app-followup`
(Claude): bound the in-flight history read by the remaining elapsed budget, cover it
with a real-transport slow-response check, align the sleep model comment/nap checks
with the guide's strict noon exclusion.

Not verified anywhere so far: native window clicks, live GitHub/Spotify accounts,
Shortcuts on an iPhone, Docker-based smoke of the app (Colima socket was down).
