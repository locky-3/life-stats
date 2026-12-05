# Codex final recheck of ws-devops-docs

Reviewed `feat/ws-devops-docs` at `037e082be7c744e4ceadc09690b22fcb730ceca7` against the two round-two findings.

- **Origin-guard documentation.** `README.md:166` and `docs/security.md:19` both identify connector push POSTs as exempt from the browser origin guard and explain their bearer authentication. The detailed table includes the `same-site` and `cross-site` fetch markers. These statements match the middleware at `backend/statquest/api/runtime.py:64` and the token check at `backend/statquest/api/data.py:145`.
- **MQTT startup.** `Makefile:124` and `.github/workflows/ci.yml:138` explicitly target `statquest`, which has no dependency on Mosquitto. With `COMPOSE_PROFILES=mqtt`, Compose 5.8.1 dry runs of both startup commands selected only `statquest`. The control run with the service argument omitted selected both `statquest` and `mosquitto`. No containers were started for this recheck.

`git diff --check 037e082^ 037e082` passed. The parent independently ran 513 backend tests, 178 frontend tests, 14 script tests, and 11 Playwright tests on the earlier combined candidate. This recheck used the commit diff and targeted Compose dry runs.

VERDICT: APPROVE
