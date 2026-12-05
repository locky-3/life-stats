# Decision 0008: incremental merge gate before e2e exists (2026-12-05)

Playwright e2e and `docker compose` come from ws-devops-docs, which is merged last. Until then, each branch merges into
`integration` when every reviewer approves AND the full backend + frontend lint/type/unit suites + gitleaks pass on
`integration`. After that `main` is fast-forwarded and pushed (user instruction). The full compose + e2e gate runs on
`integration` once devops-docs merges, and again in Phase 4 from a fresh clone. A failure there is bisected by
reverting branches on `integration`.
