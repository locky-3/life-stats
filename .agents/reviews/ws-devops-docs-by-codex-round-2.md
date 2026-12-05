# Codex re-review of ws-devops-docs

Reviewed `feat/ws-devops-docs` at `44a89c0dac2454247c21d0f7e0dfe2ef8f85e887` against the six required changes in the first Codex review.

| Required change | Result |
| --- | --- |
| Exclude nested dotenv files | Passed. A Buildx `FROM scratch` probe exported the filtered context to a local directory. The visible control survived. Root `.env` and `.env.example`, `frontend/.env.local`, and `backend/statquest/.env` were absent. CI includes the nested-file probe. |
| Isolate the local e2e stack and cleanup | Passed for project and data isolation. Compose 5.8.1 rendered separate project-scoped volumes and networks, an ephemeral loopback port, and a dedicated local test image tag. A stubbed Docker CLI forced startup to exit 42 and recorded volume teardown against the same PID-scoped project and removal of its exact image tag. The normal project rendered with its fixed port and its own volume. |
| Narrow the Gitleaks exception | Passed. The custom exception is gone. Gitleaks 8.30.1 scanned 103 commits reachable from the reviewed head with zero findings. The workflow control produced one redacted finding and returned the expected exit code 23. |
| Pin Docker base images by multi-platform manifest digest | Passed. Registry inspection of the pinned Node, Python, uv and optional Mosquitto references resolved all four digests to OCI indexes containing Linux amd64 and arm64 manifests. |
| Exercise configured push auth and use the accessible rules editor | Passed for configuration and test assertions. Compose rendered forced demo and a synthetic push token while excluding the fixture dotenv token and MQTT host. CI and the local target enable the strict assertion for both missing and incorrect credentials. The app maps these requests to 401 with a configured token. The rules test locates a textbox within the contractual editor test ID. |
| Match the demo traffic and browser security claims to runtime behavior | The demo wording now scopes the no-outbound claim to the unconfigured default. The DNS-rebinding claim was removed. The CSRF coverage still needs the route exception described below. |

`actionlint` 1.7.12 passed on the reviewed workflow. The parent is running the full Docker and Playwright check on the combined candidate. This review used rendered Compose configurations and simulated startup failure without starting or tearing down a Compose project. Hosted GitHub Actions execution was outside this review.

## Required change

- **Describe the push route exception to the browser origin guard.** `docs/security.md:19` says state-changing API calls are refused when cross-site or when the origin mismatches. `README.md:166` also describes the guard over browser requests that change data. The middleware explicitly exempts push POSTs at `backend/statquest/api/runtime.py:64`–`69`. Their protection is the bearer token checked at `backend/statquest/api/data.py:145`–`153`. Scope the CSRF claims in both places to the covered API routes and state that push POSTs use bearer authentication in place of the origin guard. The detailed table can also reflect that the guard rejects the `same-site` fetch marker for covered routes.

## Additional observation

- `make e2e-ci` inherits `COMPOSE_PROFILES` from the process environment. With `COMPOSE_PROFILES=mqtt`, Compose also selects Mosquitto, which retains its fixed loopback port 1883 and can conflict with a running normal broker. A rendered configuration reproduced the broker selection. The project-scoped volumes and cleanup still isolate the normal data.

VERDICT: REQUEST_CHANGES
