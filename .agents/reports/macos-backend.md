# macOS backend

- **Daily metrics.** The source filter reads raw events for one connector and uses the configured timezone
  and catalog day anchors. API tests cover sleep across local midnight, fallback to the start time,
  workouts, cross-source isolation, default dates, empty results and invalid parameters. Requests without
  a source still use the dashboard engine.
- **GitHub.** The profile read validates and normalizes GraphQL data. Missing, invalid or disabled
  configuration returns 409. Upstream failures return a generic 502 and leave event pulls independent.
  Credential validation is shared with the existing GitHub connector. HTTPX and httpcore emit warnings
  and errors only because their lower-level logs can include provider response headers and status text.
  [GitHub GraphQL Users reference](https://docs.github.com/en/graphql/reference/users)
- **Avatars.** The server fetches avatars on request from the fixed GitHub host without credentials.
  It accepts four image media types and stops reading as soon as the response exceeds 256 KiB. Mocked
  tests cover successful responses, invalid IDs, rejected types and encodings, redirects, failures and
  the streaming size limit.
- **Handoff.** The three endpoints are documented in the desktop section of CONTRACTS.md and recorded
  in decision 0013. Generated OpenAPI exposes the expected parameters, GitHub 409 and 502 errors, and all
  four avatar media types.

## Verification

Run the first five commands from `backend/` and Gitleaks from the repository root.

| Command | Result |
| --- | --- |
| `uv sync` | Resolved and checked 96 packages. |
| `uv run ruff check .` | All checks passed. |
| `uv run ruff format --check .` | 67 files already formatted. |
| `uv run mypy statquest` | Success, no issues in 39 source files. |
| `uv run pytest -q` | 549 passed, 2 warnings in 44.27s, including 36 desktop API cases. |
| `gitleaks detect --no-banner` | No leaks found. |

The two dependency deprecation warnings also appeared in the checkpoint tests. GitHub calls in the
desktop tests were mocked with RESPX. Live GitHub and packaged macOS verification remain outside the
backend gate. There are no backend blockers, new dependencies or proposals.
