# Review: ws-connectors-a by claude (Claude Opus 5.5)

Reviewed head: `ae0be5a` (`feat/ws-connectors-a`). Review branch: `review/ws-connectors-a-claude`.

## Summary

The manual, webhook, GitHub and WakaTime connectors are carefully written. Secrets stay out of errors (tested),
pagination links are restricted to the original host, the GitHub 1000-result cap is handled by splitting, the
`Authorization` values are validated against header injection, timeouts are 20 s, and there are no redirects or
external calls beyond the configured API. Checks are green.

Three defects can silently lose user data, so this is REQUEST_CHANGES. Each one has a strict-xfail test on this
branch: (1) webhook readings without `id`/`ts` overwrite earlier days, (2) WakaTime never fetches days between the
last sync and yesterday, (3) GitHub misses commits that reach the default branch with committer dates older than
one day. The mock findings from the orchestrator review (gap backfill, periodic short nights/great days, demo
guarantee) are not repeated here, and I agree with them.

## Check results (run on `ae0be5a`)

| Check | Result |
|---|---|
| `uv sync` | ok |
| `uv run ruff check .` | All checks passed! |
| `uv run ruff format --check .` | 22 files already formatted |
| `uv run mypy` | Success: no issues found in 14 source files |
| `uv run pytest` | 73 passed |
| `gitleaks detect --no-banner --redact` | no leaks found |

After my test commit `e868156`: ruff/format/mypy green, `pytest` = 73 passed, 4 xfailed (strict). With `--runxfail`,
each of the 4 fails on the asserted behaviour (not on setup).

Ownership: `git diff --stat main...feat/ws-connectors-a` only touches the owned connector/test/doc paths plus the report
and proposal. ✅ No dependencies added.

## Findings

### Major

**M1. webhook: id-less readings collapse across days (silent history loss).**
`backend/statquest/connectors/webhook/__init__.py:87-95`: when `id` is absent, the dedupe key is
`sha256(canonical(raw entry))`, computed *before* `ts` defaults to "now". Any client that sends the same reading
without `id`/`ts` (the most natural iOS Shortcut / cron payload: `{"kind":"mood","value":4}`,
`{"kind":"custom.pushups","value":50,"unit":"reps"}`) gets the same `source_event_id` every time. Core upserts on
`(source, source_event_id)`, so today's push **moves** yesterday's row to today, and yesterday loses its mood/pushups,
which breaks streaks and quests. The docs ("Include a stable timestamp with retried readings") do not warn about this.
Test: `tests/connectors/webhook/test_webhook_review.py::test_identical_readings_without_id_or_ts_on_different_days_are_distinct`.
Fix: when `id` is absent, hash the canonical JSON of the *resolved* event (the input plus the effective `ts`, e.g.
`entry | {"ts": ts.isoformat()}` when `ts` was omitted). Retries that include a `ts` stay idempotent, and readings
without a `ts` stay distinct. Update the existing test `test_webhook_hashes_canonical_input_before_defaults` (it pins the
buggy behaviour) and the webhook docs to say: "without `id` and `ts`, every push is a new event; send `id` or `ts` to
make retries idempotent".

**M2. wakatime: days between the last sync and yesterday are never fetched.**
`backend/statquest/connectors/wakatime/__init__.py:181`: `start = today - 1 day` whenever `since` is set, ignoring
`since`. If the app is off for a weekend or a holiday, or WakaTime is down for > 1 day (each failed pull leaves `since`
unchanged, but the next successful pull still only reads two days), the days in between stay empty forever. INT drops
and coding streaks break. This is the same class of bug as orchestrator finding #1 for mock, but in a real connector,
where the data cannot be regenerated.
Test: `tests/connectors/wakatime/test_wakatime_review.py::test_incremental_pull_backfills_days_since_last_sync`.
Fix: `start = max(today - 89d, min(today - 1d, since.astimezone(zone).date() - 1d))` (the existing weekly windowing already
handles longer ranges). Update the docs sentence "Later pulls update today and yesterday".

**M3. github: commits that land on the default branch later are missed (1-day replay is too short for commit search).**
`backend/statquest/connectors/github/__init__.py:203-205` + `:255-256`: commit search only indexes default branches and
filters on `committer-date`. In the usual PR workflow (feature branch with commits over several days, merged with a merge
commit or rebase-merge, both of which keep the commits' committer dates), those commits become searchable only at merge
time. By then their committer date is older than `cursor - 1 day`, so every later pull excludes them. For a typical user,
most commits are never counted. The 90-day first pull finds them, which makes the gap inconsistent.
Test: `tests/connectors/github/test_github_review.py::test_commits_merged_later_with_older_committer_dates_are_counted`
(the respx search mock filters by the queried `committer-date` range, as GitHub does).
Fix: replay a much longer window for commit search (e.g. 30 days, or the full 90 days: ids are SHAs so it is idempotent,
and it costs one search query plus ≤ 10 pages). Keep the short overlap for PR searches if you want. Mention in
`docs/connectors/github.md` that commits count when they reach the default branch, dated by their committer date.

### Minor (suggestions, not blocking)

1. **webhook: misleading error for an unknown kind.** `webhook/__init__.py:83-86`: `{"kind":"stepz","value":1}` →
   `event[0]: unit is required`. Check `is_valid_kind` first, as manual does (`manual/__init__.py:42`). Test:
   `test_webhook_review.py::test_unknown_kind_error_names_the_kind` (strict xfail).
2. **github: search rate limit on large backfills.** The search API allows 30 requests/min. A user with ≳ 2,000 commits
   in 90 days needs > 30 search calls on the first pull (split queries also throw away their first page). The 403 then
   aborts the whole pull, and the next pull starts the same 90-day backfill again, so the first sync can fail every hour
   indefinitely. Suggestions: when `X-RateLimit-Resource: search` and the reset is ≤ 60 s away, `asyncio.sleep` until the
   reset. Or persist per-range progress in `state`. Or reuse the first page when `total_count` ≤ 1000.
3. **github: HTTP 422 is not mapped.** `author:<nonexistent-user>` makes `/search/commits` and `/search/issues` return
   422 ("cannot be searched…"). The user sees "GitHub returned HTTP 422". Map 422 on search to `ConnectorConfigError`,
   e.g. "GitHub could not search for this username; check STATQUEST_GITHUB_USERNAME".
4. **wakatime: free-plan history (unverified).** Hosted WakaTime free accounts have limited history. If the API answers
   older windows with 402/403 instead of empty data, the 90-day first pull raises on the oldest window and never completes,
   because each retry is another first pull. I couldn't verify this offline. Suggestion: request windows newest-first and
   stop (or skip) at the first 402 for an old window, and add a respx test for it.
5. **wakatime: stale languages.** Re-pulls overwrite `date:language` rows but never remove a language that disappears
   from today's summary (e.g. a project deleted in WakaTime). This is acceptable, but worth a line in the docs.
6. **github tests:** nothing covers a body-only secondary rate limit (403 with "You have exceeded a secondary rate
   limit" and no headers), `incomplete_results: true`, the one-second split error, or a 422.
7. **manual/webhook timestamps:** `_localize` (`replace(tzinfo=…)`) silently accepts nonexistent local times
   (e.g. `2026-03-29T02:30:00` in Europe/Warsaw) and takes `fold=0` for ambiguous ones. That's fine for a self-reported
   value, but add a test pinning the behaviour. `_localize` is duplicated in both modules.

### Nit

- github: when the same SHA appears in a fork and upstream, the `repo` attribute depends on search order (last one wins).
- `docs/connectors/wakatime.md`: the "Wakapi setup" link points to `#browser-extension`. Link to Wakapi's API/compat
  docs instead.
- `docs/connectors/github.md`: a fine-grained token sees only one resource owner. Reviews and commits in other orgs' repos
  are invisible unless that org approves the token. Mention it, or mention a classic token (`repo`, `read:user`) as an
  alternative.
- `docs/connectors/webhook.md`: add a ready-to-run `curl` example with the `Authorization` header.

## Brief compliance (excluding mock, see orchestrator review)

| Item | Status |
|---|---|
| manual: ManualEntryIn, canonical unit default, custom unit required, uuid4, note → attributes, PayloadError | ✅ |
| webhook: single/batch, ≤ 1000, 5 MiB, indexed errors, id or sha256 | ⚠️ M1 (dedupe semantics) |
| github: commits + PR opened/merged/reviewed, pagination, rate limit → ConnectorError w/ retry, 401 → auth, state cursor, check `/user` | ⚠️ M3 |
| wakatime: per-language daily `coding_time`, `date:language` ids, base_url, re-pull 2 days, auth (decision 0002) | ⚠️ M2 |
| tests: happy path, idempotency, error mapping, config, respx, pagination, 401/403/429, no network | ✅ (gaps under Minor 6) |
| docs: what/kinds/credentials/env/privacy/troubleshooting | ✅ (nits) |

VERDICT: REQUEST_CHANGES
1. webhook: when `id` is absent, include the effective `ts` in the dedupe hash so readings without `id`/`ts` don't overwrite earlier days. Update `test_webhook_hashes_canonical_input_before_defaults` and the webhook docs, and remove the xfail on `test_identical_readings_without_id_or_ts_on_different_days_are_distinct`.
2. wakatime: on incremental pulls, fetch from `min(yesterday, local date of since − 1)` (bounded to 90 days) instead of only the last 2 days. Update the docs and remove the xfail on `test_incremental_pull_backfills_days_since_last_sync`.
3. github: widen the commit-search replay window (≥ 30 days, or the full 90) so commits merged to the default branch later with older committer dates are counted. Update the docs and remove the xfail on `test_commits_merged_later_with_older_committer_dates_are_counted`.
