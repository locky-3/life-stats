# Rules for every builder agent (read fully before starting)

You are one builder in a multi-agent team building **Statquest**: a self-hosted, local-first app that turns
real-life data into an RPG character sheet. The interfaces were fixed up front so teams can work in parallel.

## Setup (do this first)
1. You run in **your own git worktree**, which was created for you from `main`. Create your branch right away:
   `git switch -c feat/<ws>` (if it already exists: `git switch feat/<ws>`). All commits go on that branch.
   Never commit to `main`, never merge, never push, never touch other worktrees or the main checkout.
2. Read `CONTRACTS.md` (all of it), `backend/statquest/contracts.py`, `backend/statquest/api/schemas.py`,
   `backend/statquest/schema.sql`, `docs/ADR/0001-architecture-baseline.md`, and your brief `.agents/tasks/<ws>.md`.
3. Toolchain on this Mac: `uv` (Python 3.12 via `backend/.python-version`), `node`/`npm` (Node 26), `docker`
   (Colima), `gitleaks`. Backend: `cd backend && uv sync`. Never use the system `python3` (3.15).

## Hard rules
- **Ownership:** edit only the paths your brief lists as owned (CONTRACTS.md §9). You may READ anything.
- **Contracts are frozen for you.** If a contract is wrong or missing something, do NOT edit it. Write
  `.agents/proposals/<ws>-<topic>.md` (problem, proposed change, impact on other workstreams) and keep going
  against the current contract, using a local adapter or workaround inside your own paths.
- **Dependencies:** you may ADD Python deps to `backend/pyproject.toml` (`uv add …`, commit `uv.lock`). Never
  remove or downgrade. Frontend deps are free within `frontend/`. List every added dep in your report.
- **Tests for everything you write.** Unit tests plus integration tests where relevant. Tests never hit the
  network (use `respx` / fixtures / fakes). Never weaken, skip or delete tests to get green.
- **Green before you finish** (CONTRACTS.md §10): for backend work, `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest`
  (the whole suite, including the existing contract tests). For frontend work, lint + typecheck + test + build. Plus
  `gitleaks detect --no-banner --redact` from the repo root.
- **Security:** never commit secrets, real personal data or API keys (use obviously fake values like
  `ghp_FAKE_TEST_TOKEN`). Never log secrets or put them in error messages. No `eval`, `pickle`, `yaml.load`
  (use `yaml.safe_load`), no shell=True, parameterised SQL only, defusedxml for XML, guard file paths against traversal.
- **Privacy:** no telemetry, no external CDNs or analytics at runtime. Local-first.
- **Commits:** small, conventional (`feat(core): …`, `test(engine): …`, `docs(connectors): …`). End each
  message with a trailer naming your model, e.g. `Co-Authored-By: <your model name> <noreply@…>`.
- If you are blocked on something that only the orchestrator or user can decide, write it in your report
  and finish the rest. Don't stall.

## Finish
Write `.agents/reports/<ws>.md` and commit it. Include: what was done (by module), how to run/test it,
deviations from the brief or contract (and why), dependencies added, proposals filed, known gaps and open issues,
and the exact output summary of the final green check run. Your last message: `branch feat/<ws>, head <sha>, checks <state>`.
