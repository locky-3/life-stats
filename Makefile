# Statquest developer commands. Run `make help` for the list.
#
# Toolchain: uv (Python 3.12 is fetched by uv), Node 22+ / npm, Docker with compose v2, gitleaks.
# Never uses the system python: every Python command goes through `uv run`.

SHELL := /bin/bash
.DEFAULT_GOAL := help

BACKEND  := backend
FRONTEND := frontend
E2E      := e2e
UV       := uv run --project $(BACKEND)
BASE_URL ?= http://localhost:8080

.PHONY: help install dev dev-backend dev-frontend test test-backend test-scripts test-frontend \
        lint lint-backend lint-scripts lint-frontend typecheck format env env-check secrets \
        build up down logs reset e2e e2e-install e2e-ci screenshots check

help: ## Show this help
	@awk 'BEGIN {FS = ":.*## "} /^[a-zA-Z0-9_-]+:.*## / {printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

# ---------------------------------------------------------------------------- setup

install: ## Install backend, frontend and e2e dependencies
	cd $(BACKEND) && uv sync --locked
	cd $(FRONTEND) && npm ci
	cd $(E2E) && npm ci

# ---------------------------------------------------------------------------- dev

dev: ## Backend on :8000 with reload + Vite on :5173 (proxies /api). Ctrl+C stops both
	@trap 'kill 0' EXIT INT TERM; \
	  $(MAKE) --no-print-directory dev-backend & \
	  $(MAKE) --no-print-directory dev-frontend & \
	  wait

dev-backend: ## Only the API (http://127.0.0.1:8000), auto-reload. Reads ./.env, data in ./data
	$(UV) uvicorn statquest.main:app --reload --reload-dir $(BACKEND)/statquest --host 127.0.0.1 --port 8000

dev-frontend: ## Only the Vite dev server (http://localhost:5173)
	cd $(FRONTEND) && npm run dev

# ---------------------------------------------------------------------------- quality

test: test-backend test-scripts test-frontend ## All unit/integration tests

test-backend: ## Backend test suite (pytest)
	cd $(BACKEND) && uv run pytest

test-scripts: ## Tests for scripts/ (e.g. the .env.example generator)
	cd scripts && uv run --project ../$(BACKEND) pytest

test-frontend: ## Frontend tests (vitest)
	cd $(FRONTEND) && npm test -- --run

lint: lint-backend lint-scripts lint-frontend env-check secrets ## Every linter, type checker and repo check

lint-backend: ## ruff + ruff format --check + mypy --strict
	cd $(BACKEND) && uv run ruff check . && uv run ruff format --check . && uv run mypy

lint-scripts: ## ruff on scripts/
	cd scripts && uv run --project ../$(BACKEND) ruff check . && uv run --project ../$(BACKEND) ruff format --check .

lint-frontend: ## eslint + tsc for the SPA, tsc for e2e
	cd $(FRONTEND) && npm run lint && npm run typecheck
	cd $(E2E) && npm run typecheck

typecheck: ## Type checks only (mypy, tsc)
	cd $(BACKEND) && uv run mypy
	cd $(FRONTEND) && npm run typecheck
	cd $(E2E) && npm run typecheck

format: ## Auto-format backend, scripts and frontend
	cd $(BACKEND) && uv run ruff format . && uv run ruff check --fix .
	cd scripts && uv run --project ../$(BACKEND) ruff format . && uv run --project ../$(BACKEND) ruff check --fix .
	cd $(FRONTEND) && npm run format

env: ## Regenerate .env.example from core settings and connector config_fields
	$(UV) python scripts/gen_env_example.py

env-check: ## Fail if .env.example is stale
	$(UV) python scripts/gen_env_example.py --check

secrets: ## Scan the git history for secrets
	gitleaks detect --no-banner --redact

check: lint test ## Everything CI runs except Docker and e2e

# ---------------------------------------------------------------------------- docker

build: ## Build the Docker image (statquest:local)
	docker compose build

up: ## Build and start in the background, wait until healthy -> http://localhost:8080
	docker compose up --build --detach --wait
	@echo "Statquest is running at $(BASE_URL)"

down: ## Stop the containers (keeps your data volume)
	docker compose down

logs: ## Follow the app logs
	docker compose logs -f statquest

reset: ## Stop and DELETE the data volume (demo data, your rules and imported events)
	docker compose down --volumes

# ---------------------------------------------------------------------------- e2e

e2e-install: ## Install the e2e deps and Chromium
	cd $(E2E) && npm ci && npx playwright install chromium

e2e: ## Playwright against BASE_URL (default: the compose stack, started if needed)
	@if [ "$(BASE_URL)" = "http://localhost:8080" ]; then $(MAKE) --no-print-directory up; fi
	cd $(E2E) && BASE_URL=$(BASE_URL) npx playwright test

e2e-ci: ## Fresh stack (empty volume) -> e2e -> tear down; what CI does
	docker compose down --volumes
	docker compose up --build --detach --wait
	status=0; (cd $(E2E) && BASE_URL=$(BASE_URL) npx playwright test) || status=$$?; \
	  if [ $$status -ne 0 ]; then docker compose logs statquest | tail -200; fi; \
	  docker compose down --volumes; exit $$status

screenshots: ## Recapture docs/images/*.png from the running stack
	cd $(E2E) && BASE_URL=$(BASE_URL) npm run screenshots
