# macOS backend

- **Daily metrics.** The source filter reads raw events for one connector and uses the configured timezone
  and catalog day anchors. API tests cover sleep across local midnight, fallback to the start time,
  workouts, cross-source isolation, default dates, empty results and invalid parameters. Requests without
  a source still use the dashboard engine.
- **GitHub.** GraphQL errors alongside a usable user profile return 200 with the available fields and
  `partial: true`. Missing, invalid or disabled configuration returns 409. Upstream HTTP or network
  failures and unusable profiles return a generic 502. The profile read has a 10-second total request
  deadline and runs independently of event pulls. Credential validation is shared with the existing
  GitHub connector. HTTPX and httpcore emit warnings and errors only because their lower-level logs can
  include provider response headers and status text.
  [GitHub GraphQL Users reference](https://docs.github.com/en/graphql/reference/users)
- **Avatars.** The server accepts positive signed 64-bit IDs in ASCII decimal digits without leading
  zeros or a sign. It fetches avatars from the fixed GitHub host without credentials, with a 5-second
  total request deadline and a 256 KiB streaming cap. Mocked tests cover successful responses, invalid
  IDs, rejected media types and encodings, redirects, failures and the streaming size limit.
- **Handoff.** All three endpoints appear in §4 and §11 of CONTRACTS.md. Decision 0013 links to §11.
  Generated OpenAPI exposes the `partial` flag, the source filter, the avatar ID pattern, GitHub 409
  and 502 errors, and all four avatar media types.

## Verification

Run the first five commands from `backend/` and Gitleaks from the repository root.

| Command | Result |
| --- | --- |
| `uv sync` | Resolved and checked 96 packages. |
| `uv run ruff check .` | All checks passed. |
| `uv run ruff format --check .` | 68 files already formatted. |
| `uv run mypy statquest` | Success, no issues in 39 source files. |
| `uv run pytest -q` | 563 passed, 2 warnings in 45.12s, including 50 desktop API cases. |
| `gitleaks detect --no-banner` | No leaks found. |

The two dependency deprecation warnings also appeared in the checkpoint tests. The review repro now
passes as a regular test with either a null collection or a null calendar. Desktop tests use RESPX to
exercise partial and fatal GraphQL responses and both deadlines during response streaming. Live GitHub
and packaged macOS verification remain outside the backend gate.
