# 0018 — Merge health-docs-safe after round 3

Date: 2026-12-06 · Decided by: orchestrator · Workstream: health-docs-safe

Codex round 3 (`db7a168`) returned REQUEST_CHANGES. It raised one wording blocker and one nit, all
about what a **late first Shortcuts run** covers:
- exported activity outside the recipe windows does remain;
- the sleep seam split only holds when the first window reaches back to `Cutover`;
- a workout ending exactly at the rounded `Cutover` can also be in neither source.

All three are accuracy fixes of a few sentences, with no behaviour or procedure involved. The round
limit was reached, so the orchestrator applied them directly in `8427014`, using Codex's suggested
wording, and merged the branch. Codex reported no other issues: the round 1–2 fixes, the CONTRACTS.md
consistency (merge-tree checked) and the absence of any destructive repair (decision 0017) were all
confirmed. Gates: 57 Apple Health tests and 69 Swift checks passed (Codex r3), plus the full
integration gate below.
