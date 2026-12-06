# 0017 — health-docs: ship the safe parts, hold the repair recipes

Date: 2026-12-06 · Decided by: orchestrator · Workstream: health-docs

## Context

`feat/health-docs` went through three Codex review rounds. Each round fixed the reported cases. Each
round also found new cases where following the guided overlap repair (range DELETE, then bounded
re-import) **deletes data the user cannot get back without a backup**. In round 3 (`73badc8`):

- export-only workouts inside the delete range are lost;
- a newer ZIP missing older sleep is approved by the history script;
- a Shortcuts-only kind such as `screen_time` loses its history.

Date-range deletes driven by hand-run docs cannot prove that the replacement export covers what is
deleted. More doc rounds would keep finding edges.

## Decision

1. **Do not merge** the guided repair procedures from `feat/health-docs` (kept at `73badc8` for reference).
2. **Ship the safe parts** in a narrowed workstream (`health-docs-safe`, from `main`):
   - the `docs/macos/install.md` sync-timing wording;
   - the `docs/connectors/apple_health.md` API reference for upload, bounded or kind-filtered import and range DELETE. Fix r3 nit 4 so both validation rules from decision 0016 are stated;
   - the `.agents/proposals/macos-app-api.md` status update.
3. In `docs/macos/apple-health-shortcuts.md`, keep main's conservative guidance. Only replace the
   now-false "the API cannot remove Apple Health events" text. The new text says a range DELETE
   exists, points to the API reference, and warns plainly that it removes **every** Apple Health row
   of the selected kinds and days, export-only data included. It also says to back up first, and
   that there is no guided double-count repair yet.
4. A safe repair needs backend support, for example a dry-run that returns per-kind and per-day
   counts, or deduplication by origin and identity. That is a future workstream that needs the
   user's go-ahead, so it is not started.

## Amendment (2026-12-06, after health-docs-safe Codex r2)

Scope point 3 also covers factual corrections to the existing cutover and Settings text in
`docs/macos/apple-health-shortcuts.md` (recipe coverage windows, seam conditions, latest
measurement time). These were reviewer-found inaccuracies, not new procedures. The
delete-and-reimport sentence in CONTRACTS.md §2 was replaced with the same no-guided-repair wording.
