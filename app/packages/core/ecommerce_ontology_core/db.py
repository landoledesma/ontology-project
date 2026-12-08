from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

import psycopg
from psycopg.rows import dict_row

from ecommerce_ontology_core.settings import Settings, get_settings

MIGRATION_SQL = """
CREATE SCHEMA IF NOT EXISTS catalog;
CREATE SCHEMA IF NOT EXISTS ontology;
CREATE SCHEMA IF NOT EXISTS harness;

-- ==================== CATALOG ====================
CREATE TABLE IF NOT EXISTS catalog.batches (
    batch_id TEXT PRIMARY KEY,
    store_id TEXT NOT NULL,
    dataset_name TEXT NOT NULL,
    dataset_version TEXT NOT NULL,
    zip_sha256 TEXT NOT NULL,
    files_count INTEGER NOT NULL,
    raw_records_count INTEGER NOT NULL,
    status TEXT NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS catalog.manifest_files (
    batch_id TEXT NOT NULL REFERENCES catalog.batches(batch_id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    source TEXT NOT NULL,
    resource TEXT NOT NULL,
    account TEXT NOT NULL,
    batch_label TEXT NOT NULL,
    format TEXT NOT NULL,
    rows_count INTEGER NOT NULL,
    bytes_size BIGINT NOT NULL,
    sha256 TEXT NOT NULL,
    extracted_at TIMESTAMPTZ NOT NULL,
    storage_uri TEXT NOT NULL,
    PRIMARY KEY (batch_id, path)
);

CREATE INDEX IF NOT EXISTS idx_manifest_resource_extracted
    ON catalog.manifest_files (source, resource, extracted_at);

CREATE TABLE IF NOT EXISTS catalog.published_datasets (
    layer TEXT NOT NULL,
    dataset_name TEXT NOT NULL,
    version TEXT NOT NULL,
    cut_t TEXT NOT NULL,
    storage_uri TEXT NOT NULL,
    row_count BIGINT NOT NULL,
    sha256 TEXT NOT NULL,
    published_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (layer, dataset_name, cut_t)
);

-- ==================== ONTOLOGY ====================
CREATE TABLE IF NOT EXISTS ontology.graph_versions (
    graph_uri TEXT PRIMARY KEY,
    cut_t TEXT NOT NULL,
    ontology_version TEXT NOT NULL,
    trig_storage_uri TEXT NOT NULL,
    ontology_ttl_uri TEXT NOT NULL,
    shapes_ttl_uri TEXT NOT NULL,
    triple_count INTEGER NOT NULL,
    shacl_conforms BOOLEAN NOT NULL,
    published_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS ontology.evidence_index (
    evidence_id TEXT PRIMARY KEY,
    cut_t TEXT NOT NULL,
    container TEXT NOT NULL,
    path TEXT NOT NULL,
    source_path TEXT NOT NULL,
    locator_type TEXT NOT NULL,
    row_number INTEGER,
    page_number INTEGER,
    section TEXT,
    sha256 TEXT,
    known_at TIMESTAMPTZ NOT NULL,
    extracted_at TIMESTAMPTZ NOT NULL,
    allowed_roles TEXT[] NOT NULL,
    summary TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS ontology.shacl_validations (
    id SERIAL PRIMARY KEY,
    graph_uri TEXT NOT NULL,
    conforms BOOLEAN NOT NULL,
    report_text TEXT NOT NULL,
    validated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ==================== HARNESS ====================
CREATE TABLE IF NOT EXISTS harness.store_memberships (
    store_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('Finanzas', 'Compras', 'Marketing', 'Soporte')),
    active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (store_id, user_id, role)
);

CREATE TABLE IF NOT EXISTS harness.jobs (
    job_id TEXT PRIMARY KEY,
    idempotency_key TEXT UNIQUE,
    store_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    role TEXT NOT NULL,
    cut_t TEXT NOT NULL,
    mode TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    question TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'denied', 'failed')),
    result_json JSONB,
    events_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    error_message TEXT,
    credits_reserved INTEGER NOT NULL DEFAULT 1,
    tokens_used INTEGER NOT NULL DEFAULT 0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_harness_jobs_status
    ON harness.jobs (status, created_at);

CREATE TABLE IF NOT EXISTS harness.audit_runs (
    run_id TEXT PRIMARY KEY,
    store_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    role TEXT NOT NULL,
    cut_t TEXT NOT NULL,
    mode TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    question TEXT NOT NULL,
    status TEXT NOT NULL,
    tool_calls JSONB NOT NULL DEFAULT '[]'::jsonb,
    citations JSONB NOT NULL DEFAULT '[]'::jsonb,
    tokens_used INTEGER NOT NULL DEFAULT 0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS harness.access_denials (
    id SERIAL PRIMARY KEY,
    store_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    role TEXT NOT NULL,
    cut_t TEXT NOT NULL,
    attempted_resource TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS harness.credit_ledger (
    id SERIAL PRIMARY KEY,
    store_id TEXT NOT NULL,
    job_id TEXT,
    delta INTEGER NOT NULL,
    reason TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS harness.action_proposals (
    proposal_id TEXT PRIMARY KEY,
    store_id TEXT NOT NULL,
    role TEXT NOT NULL,
    cut_t TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('proposed', 'approved', 'rejected')),
    evidence_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    decided_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""


@contextmanager
def get_conn(settings: Settings | None = None) -> Iterator[psycopg.Connection]:
    cfg = settings or get_settings()
    conn = psycopg.connect(cfg.database_url, row_factory=dict_row)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def run_migrations(settings: Settings | None = None) -> None:
    with get_conn(settings) as conn:
        with conn.cursor() as cur:
            cur.execute(MIGRATION_SQL)
            # Seed default memberships for demo roles
            for role in ("Finanzas", "Compras", "Marketing", "Soporte"):
                cur.execute(
                    """
                    INSERT INTO harness.store_memberships (store_id, user_id, role, active)
                    VALUES (%s, %s, %s, TRUE)
                    ON CONFLICT (store_id, user_id, role) DO NOTHING
                    """,
                    ("taller-brumaveta", f"demo-{role.lower()}", role),
                )
