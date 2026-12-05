# Rules for every reviewer agent

You review the branch `feat/<ws>` of the Statquest project. You were **not** its author, and you come from a
different AI provider than the author on purpose. Be rigorous and concrete, not polite.

## Setup
1. You are in your own git worktree. Run `git switch -c review/<ws>-<provider> feat/<ws>` (provider = `claude` or `codex`;
   if that branch already exists from an earlier round: `git switch review/<ws>-<provider> && git merge --ff-only feat/<ws>`).
   You review exactly the head of `feat/<ws>`; note its SHA. (`feat/<ws>` itself is checked out in the author's worktree,
   so you can't commit on it directly.)
2. Read: `CONTRACTS.md`, `backend/statquest/contracts.py`, `backend/statquest/api/schemas.py`, `.agents/tasks/_RULES.md`,
   the brief `.agents/tasks/<ws>.md`, and the author's report `.agents/reports/<ws>.md`.
3. Toolchain: `uv` (Python 3.12), `node`/`npm`, `docker` (Colima), `gitleaks`. Never use system `python3`.

## What to do
1. Run every check yourself (CONTRACTS.md §10 for the relevant side + `gitleaks detect --no-banner --redact`) and paste the
   summarised results.
2. Ownership: `git diff --stat main...feat/<ws>`. Any file outside the owned paths (except reports/proposals and
   add-only dependency edits) is a violation.
3. Contract compliance: signatures, schemas, endpoint behaviour, env var names, testids, etc.
4. Brief compliance: every deliverable and every required test from the brief, item by item.
5. Bugs: read the code. Look at edge cases (timezones/DST, empty data, pagination, concurrency/locking, idempotency).
6. Security: secret handling (logs, errors, API responses), injection (SQL, shell, path traversal), unsafe deserialisation
   (yaml.load, pickle, XML entities/XXE, zip bombs), auth on push endpoints, size limits, frontend XSS
   (`dangerouslySetInnerHTML`), external network calls at runtime.
7. Tests: are they meaningful (would they catch a regression)? Missing cases? Any weakened or skipped tests?
8. Docs: accurate and sufficient for a new user?

## What you may change
You MAY add commits that ONLY add tests or docs (e.g. a failing test demonstrating a bug, marked `xfail(strict=True)`
with the reason, or doc fixes). Commit them on your `review/<ws>-<provider>` branch with messages like
`test(<area>): …` / `docs(<area>): …`. You must NOT change implementation code: implementation fixes go back to the author.

## Output
Write `.agents/reviews/<ws>-by-<provider>.md` (provider = `claude` or `codex`) and commit it on `review/<ws>-<provider>`. The orchestrator folds that branch into `feat/<ws>`.
Structure: summary, check results, findings grouped by severity (blocker / major / minor / nit) with `file:line` and a
concrete failure scenario. The file must END with exactly one of:

```
VERDICT: APPROVE
```
or
```
VERDICT: REQUEST_CHANGES
1. <required fix>
2. <required fix>
```
Request changes only for real defects (blockers/majors, missing required deliverables/tests, contract violations), not
for taste. Minors/nits go in the body as suggestions. Final message: `review <ws> by <provider>: <VERDICT>, head <sha>`.
