# Decision 0001: Phase 0 environment and naming (2026-12-05)

- **Name: Statquest** (chosen by the user). Python package `statquest`, env prefix `STATQUEST_`.
- **Toolchain** (approved by the user: "brew + Colima"): installed `node 26`, `uv` (provides Python 3.12.16,
  since the system has only 3.15), `gitleaks`, `colima`, `docker`, `docker-compose`.
  `~/.docker/config.json` got `cliPluginsExtraDirs` so `docker compose` finds the brew plugin.
- **Git**: the user supplied the remote `origin = https://github.com/locky-3/life-stats.git` (nothing is pushed).
  No global git identity exists, so commits use the repo-local identity `locky-3 <locky-3@users.noreply.github.com>`,
  derived from that remote. Change it with `git config user.name/user.email` and rewrite history before
  publishing if you prefer another identity.
- **Only 2 agent providers** (claude, codex) → 1 cross-provider reviewer + orchestrator review per branch.
