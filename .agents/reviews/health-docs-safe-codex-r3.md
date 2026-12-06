# Codex review of health-docs-safe, round 3

**REQUEST_CHANGES**

Reviewed `feat/health-docs-safe` at `0cb44dc`, the round-three diff from `dd97bf5`, and `main` at `ef6d0a2`.

## Findings

- **Blocker — The guide still gives readers the wrong coverage for a late first run.** At `docs/macos/apple-health-shortcuts.md:235`, the guide says activity outside the recipe windows is in neither source. In the March 29–31 example, the synthetic ZIP retained 7 pre-cutover steps on March 29 even though the first run read March 30 and 31. The 17 post-cutover steps on March 29 were missing. At `docs/macos/apple-health-shortcuts.md:214`, the new lower-bound clause describes the sleep gap, but the seam column still promises that the export and the first window split a night in progress. In the synthetic test, the export retained the first segment and the late first window missed the second segment, leaving 1 minute instead of 61. Say that exported activity remains in the totals and that activity missing from the ZIP stays missing once its Shortcuts window has passed. Qualify the sleep split with the strict window bounds.
- **Nit — Include equality in the workout example.** `docs/macos/apple-health-shortcuts.md:215` correctly requires the workout to end strictly after the rounded `Cutover` and to start within the two-day lookback. The example can say “at or before” the rounded cutover to show that a workout ending exactly at that minute can also be absent from both sources after the export has finished.

## Round-two fixes and contract

- The March 29–31 example now identifies the missing post-cutover part of March 29 and the two days the first run reads. The sleep lower bound now matches Recipe 2, and the workout eligibility rules match Recipe 3. The findings above cover the remaining wording.
- The import reference at `docs/connectors/apple_health.md:66–77` agrees with `main:CONTRACTS.md:113–118`. The 08:30 bound retained the full 300-step bucket, the 08:29:59 bound replaced it with 100, and a bound that emitted no bucket left it at 100. A separate 40-step hour stayed intact. The same sleep-session boundaries replaced the stored row, and changed boundaries added a row.
- Main's Decision 0017 amendment covers the cutover and Settings wording. The Settings explanation matches `macos/Sources/Statquest/SettingsView.swift:113–119`, which prefers the latest live measurement time and falls back to the event count or empty text.
- The branch predates `ef6d0a2`, so a standalone checkout still shows the older recovery sentence in `CONTRACTS.md`. A merge-tree check confirmed that merging into current `main` preserves main's updated contract and amended decision byte for byte. The workstream diff adds no guided range-delete-and-reimport sequence or repair script. The range-delete reference warns about export-only rows and repeated calls, and the guide's zero-value workaround replaces only the matching Shortcuts aggregate.

## Verification

- Ran `git diff dd97bf5..0cb44dc`, `git diff main...HEAD`, `git diff --check` on both ranges, and `git merge-tree --write-tree main HEAD`. The diffs passed the whitespace checks and the trial merge preserved the two files from `ef6d0a2` without conflicts.
- Ran `python -m pytest -p no:cacheprovider --basetemp <temp>/pytest backend/tests/api/test_apple_health_range.py backend/tests/connectors/apple_health` with Python 3.12.16 and the locked dependencies in a temporary environment. **57 passed** with two dependency deprecation warnings.
- Ran additional FastAPI TestClient probes against fresh temporary DuckDB databases with synthetic XML, ZIPs, and push payloads. Verified the full, partial, and unchanged hourly totals, both sleep identity cases, the modeled late steps and sleep windows, the workout cutover and lookback cases, and both export-only and Shortcuts-only DELETE counts of 1, 0, and 1 after another matching write. Also verified same-window zeroing and restoration for steps and sleep, and tokenless import with offset and origin validation.
- Ran `swift run --package-path macos --scratch-path <temp>/swift StatquestKitChecks`. **69 passed, 0 failed** with Command Line Tools linker search-path warnings.
- Read the guides, proposal, prior review, main's contract and Decisions 0015–0017, the backend routes, parser and storage, Swift Settings and sync code, and the Compose and proxy setup. The Shortcuts probes modeled the documented filters and sent only the resulting payloads to the API. iPhone Shortcuts, the native Settings view, live connectors, proxy deployment, and Docker backup and restore were inspected through code or documentation only.
