-- THIS FILE IS A CONTRACT (owned by the orchestrator). See CONTRACTS.md §3.
-- Raw/operational tables. Written by core only. Read by the engine (dbt sources).
-- Idempotent: safe to run on every startup.

CREATE TABLE IF NOT EXISTS raw_events (
    source           VARCHAR     NOT NULL,           -- connector id
    source_event_id  VARCHAR     NOT NULL,           -- stable upstream id
    kind             VARCHAR     NOT NULL,           -- METRIC_KINDS id or custom.*
    ts               TIMESTAMPTZ NOT NULL,
    end_ts           TIMESTAMPTZ,
    value            DOUBLE      NOT NULL,
    unit             VARCHAR     NOT NULL,
    attributes       JSON,                           -- JSON object, may be NULL
    ingested_at      TIMESTAMPTZ NOT NULL DEFAULT current_timestamp,
    PRIMARY KEY (source, source_event_id)
);

CREATE TABLE IF NOT EXISTS connector_state (
    connector_id     VARCHAR     PRIMARY KEY,
    state            JSON,                           -- PullResult.state
    last_sync_at     TIMESTAMPTZ,                    -- last SUCCESSFUL sync
    last_status      VARCHAR,                        -- 'ok' | 'error' | 'running' | NULL
    last_error       VARCHAR,
    events_total     BIGINT      NOT NULL DEFAULT 0
);

CREATE SEQUENCE IF NOT EXISTS sync_runs_id_seq;

CREATE TABLE IF NOT EXISTS sync_runs (
    id               BIGINT      PRIMARY KEY DEFAULT nextval('sync_runs_id_seq'),
    connector_id     VARCHAR     NOT NULL,
    trigger          VARCHAR     NOT NULL,           -- 'schedule' | 'manual' | 'push' | 'stream' | 'startup'
    started_at       TIMESTAMPTZ NOT NULL,
    finished_at      TIMESTAMPTZ,
    status           VARCHAR     NOT NULL,           -- 'running' | 'ok' | 'error'
    events_ingested  BIGINT      NOT NULL DEFAULT 0,
    error            VARCHAR
);
