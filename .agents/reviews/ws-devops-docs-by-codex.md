# Codex review of ws-devops-docs

## Summary

Reviewed `feat/ws-devops-docs` at `d5b4bd82fe103d03d0a2df367855ad6e84876828`, based on `403d7ba`. The diff against main is within the workstream's owned paths and its report and proposal exceptions. The trial merge `a3999998695ab3108b204fa68e586da65e778973` combines the reviewed head, engine `5b0745293feb88f90b5e53b0071644feb41083e0`, and frontend `0e3174e9d3f6467a89b42ed413e136e0ea557115`. The trial merge is on `tmp/devops-review-trial`.

## Check results

| Check | Result |
| --- | --- |
| Review head backend | Locked uv sync on Python 3.12.16, Ruff lint and format, and strict mypy passed. Pytest passed 221 tests with two third-party deprecation warnings. |
| Trial backend | Ruff lint and format, and strict mypy passed. Pytest passed 449 tests with the same warnings. |
| Generator and scripts | Scripts Ruff lint and format passed. Pytest passed 14 tests on both heads. `make env-check` passed and `make env` produced no diff. The built-in connector code and core settings match main. |
| Frontend and e2e typecheck | Frontend `npm ci`, lint, typecheck, 172 Vitest tests, and production build passed on the trial. E2e `npm ci`, Chromium install, and typecheck passed. |
| Workflow | `actionlint` 1.7.12 passed. All seven distinct action SHAs resolve. Checkout fetches full history for Gitleaks and workflow permissions are limited to `contents: read`. GitHub Actions and its hosted cache were outside the local trial. |
| Gitleaks | `gitleaks detect --no-banner --redact` 8.30.1 passed on the review head and trial. The synthetic allowlist check failed as described below. |
| Docker and Compose | Buildx built and loaded the image on Colima. Compose validated and started with no `.env`, the read-only root filesystem, a named data volume, and HTTP bound to loopback. Health reported demo mode and a completed recompute. UID/GID 10001, writable `/data` and `/tmp`, shipped dbt project, dbt opt-out flags, and an image of 169 MB content / 727 MB on disk were verified. |
| Playwright | `make e2e-ci` passed 11/11 using a review-specific Compose project and image tag. The CI command path, `compose up --no-build --wait` and Playwright with `CI=1`, passed 11/11 on a fresh volume, followed by 11/11 on the same volume. |
| MQTT and configured push | Both published ports were bound to loopback. Missing and incorrect bearer tokens returned 401 with a configured synthetic token. The bundled broker ingested a live sensor reading while demo mode was forced on. The first probe used a retained publish and polled for only six seconds. The retry used live publishes and waited for the minute aggregation window. The review containers, volumes, network, and Buildx builder were removed. |
| Local development | `make dev` returned HTTP 200 on the API and through the Vite proxy. |
| Documentation examples | The extracted Pomodoro example and its three tests passed Ruff, mypy, and pytest. The README rules snippet and all cookbook YAML recipes validated when applied to the shipped rules. |

## Blockers

- **Nested dotenv files enter image builds.** `.dockerignore:5` and `.dockerignore:6` exclude only root dotenv files. A Buildx context probe confirmed both `frontend/.env.local` and `backend/statquest/.env` survive filtering. `Dockerfile:27` copies the first into the frontend build stage, which can be included in the exported CI cache at `.github/workflows/ci.yml:94`. `Dockerfile:43` and `Dockerfile:66` copy the second into the final image. A local credential file under either source tree can leave the machine with a build or export. Exclude nested dotenv files and test the actual build context with synthetic sentinels.
- **The local e2e CI target can delete user data.** `Makefile:116` through `Makefile:121` uses the same Compose project and named volume as `make up`, then calls `down --volumes` before Playwright starts. Running the documented target after using Statquest deletes the DuckDB file and edited rules. Give the target a distinct test project and volume, and scope cleanup to that test stack even when startup fails.

## Major

- **The Gitleaks exception applies to credential-shaped values everywhere.** The global allowlist in `.gitleaks.toml:12` through `.gitleaks.toml:15` suppresses any matching suffix in any path or detector. In a synthetic control, stock Gitleaks reported both high-entropy bearer strings via `curl-auth-header`. The repo configuration suppressed the string with the uppercase segment and reported the control. Scope exceptions to the specific complete fixture strings or equivalent narrowly scoped findings, and retain a negative-control scan.
- **Default Docker base images are mutable.** `Dockerfile:14` through `Dockerfile:16` select Node and Python release series by tag, and uv uses a version tag. Rebuilding the same commit can use different image bytes with identical npm and uv locks. Pin defaults to multi-platform manifest digests alongside their readable tags.
- **Standard CI only tests push while it is disabled.** `.github/workflows/ci.yml:122` starts with no token and `e2e/tests/push.spec.ts:8` accepts a 503 from the unset-token guard. An authentication regression in the configured-token path would still pass this test. Test with a synthetic configured token under `STATQUEST_DEMO=true` and require 401 for missing and incorrect credentials. Also replace the CodeMirror class selector at `e2e/tests/rules.spec.ts:7` with its accessible textbox within the contract test ID.
- **Privacy and browser security claims overstate the defaults.** `README.md:159` and `docs/security.md:93` promise that demo mode makes no network requests. Registry enablement allows a real connector to run alongside `mock` when demo is explicitly forced. The MQTT smoke test ingested a real broker message while the demo badge condition was active. Scope the no-outbound claim to the unconfigured default demo. `docs/security.md:19` also lists the origin guard as a DNS-rebinding mitigation, although `backend/statquest/api/runtime.py:64` only checks origin and fetch-site information for selected methods and does not validate the host against a trusted list. Document the guard's CSRF scope and narrow `README.md:166` to the state-changing routes it covers.

## Minor and integration notes

- `README.md:51` and `README.md:213` describe the baseline's demo retention. Decision 0012 is already in main's contract. Update the reset advice when the corresponding core cleanup lands, as the decision specifies.
- `docs/rules.md:137` omits the requirement that the highest stat be positive for a `top_stat` title. An all-zero day uses the fallback title even though every stat is tied for highest.

VERDICT: REQUEST_CHANGES
1. Exclude nested dotenv files from Docker builds and verify the build context with synthetic fixtures.
2. Isolate the `make e2e-ci` project, data volume, and cleanup from the normal Statquest stack.
3. Restrict the Gitleaks exceptions to known fixtures and verify a credential-shaped negative control still triggers.
4. Pin the default Docker base images by multi-platform manifest digest.
5. Exercise configured push authentication in CI and use the accessible rules editor selector.
6. Correct the demo traffic and browser security claims to match runtime behavior.
