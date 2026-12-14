from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

import psycopg
from psycopg.rows import dict_row

from ecommerce_ontology_core.settings import Settings, get_settings

MIGRATION_SQL = """
CREATE EXTENSION IF NOT EXISTS age;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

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
    graph_name TEXT NOT NULL DEFAULT '',
    cut_t TEXT NOT NULL,
    ontology_version TEXT NOT NULL,
    trig_storage_uri TEXT NOT NULL DEFAULT '',
    ontology_ttl_uri TEXT NOT NULL DEFAULT '',
    shapes_ttl_uri TEXT NOT NULL DEFAULT '',
    triple_count INTEGER NOT NULL DEFAULT 0,
    node_count INTEGER NOT NULL DEFAULT 0,
    edge_count INTEGER NOT NULL DEFAULT 0,
    shacl_conforms BOOLEAN NOT NULL DEFAULT TRUE,
    validation_conforms BOOLEAN NOT NULL DEFAULT TRUE,
    published_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE ontology.graph_versions ADD COLUMN IF NOT EXISTS store_id TEXT NOT NULL DEFAULT 'taller-brumaveta';
ALTER TABLE ontology.graph_versions ADD COLUMN IF NOT EXISTS graph_name TEXT NOT NULL DEFAULT '';
ALTER TABLE ontology.graph_versions ADD COLUMN IF NOT EXISTS node_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE ontology.graph_versions ADD COLUMN IF NOT EXISTS edge_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE ontology.graph_versions ADD COLUMN IF NOT EXISTS validation_conforms BOOLEAN NOT NULL DEFAULT TRUE;

CREATE TABLE IF NOT EXISTS ontology.evidence_index (
    evidence_id TEXT PRIMARY KEY,
    store_id TEXT NOT NULL DEFAULT 'taller-brumaveta',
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
    valid_from TIMESTAMPTZ,
    valid_to TIMESTAMPTZ,
    is_current BOOLEAN NOT NULL DEFAULT TRUE,
    allowed_roles TEXT[] NOT NULL,
    summary TEXT NOT NULL DEFAULT ''
);

ALTER TABLE ontology.evidence_index ADD COLUMN IF NOT EXISTS store_id TEXT NOT NULL DEFAULT 'taller-brumaveta';
ALTER TABLE ontology.evidence_index ADD COLUMN IF NOT EXISTS valid_from TIMESTAMPTZ;
ALTER TABLE ontology.evidence_index ADD COLUMN IF NOT EXISTS valid_to TIMESTAMPTZ;
ALTER TABLE ontology.evidence_index ADD COLUMN IF NOT EXISTS is_current BOOLEAN NOT NULL DEFAULT TRUE;

CREATE INDEX IF NOT EXISTS idx_evidence_index_store_known
    ON ontology.evidence_index (store_id, known_at, extracted_at);

CREATE INDEX IF NOT EXISTS idx_evidence_index_fts
    ON ontology.evidence_index
    USING GIN (
        to_tsvector(
            'simple',
            coalesce(summary, '') || ' ' || coalesce(source_path, '') || ' ' || coalesce(evidence_id, '')
        )
    );

CREATE INDEX IF NOT EXISTS idx_evidence_index_summary_trgm
    ON ontology.evidence_index
    USING GIN (summary gin_trgm_ops);

CREATE INDEX IF NOT EXISTS idx_evidence_index_source_trgm
    ON ontology.evidence_index
    USING GIN (source_path gin_trgm_ops);

CREATE INDEX IF NOT EXISTS idx_evidence_index_cut_known
    ON ontology.evidence_index (cut_t, known_at, extracted_at);

CREATE TABLE IF NOT EXISTS ontology.graph_validations (
    id SERIAL PRIMARY KEY,
    graph_name TEXT NOT NULL,
    cut_t TEXT NOT NULL,
    conforms BOOLEAN NOT NULL,
    rules_checked INTEGER NOT NULL DEFAULT 0,
    violations_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    report_text TEXT NOT NULL,
    validated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_graph_validations_cut
    ON ontology.graph_validations (cut_t, validated_at DESC);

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


def get_latest_published_cut(
    settings: Settings | None = None,
    store_id: str = "taller-brumaveta",
) -> str:
    """Return the latest validated batch timestamp published for store_id (fallback to CUT_AFTER)."""
    from ecommerce_ontology_core.models import DEFAULT_LATEST_CUT

    try:
        with get_conn(settings) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT MAX(cut_t) AS latest_cut
                    FROM ontology.graph_versions
                    WHERE validation_conforms = TRUE
                      AND store_id = %s
                    """,
                    (store_id,),
                )
                row = cur.fetchone()
                if row and row.get("latest_cut"):
                    return str(row["latest_cut"])
    except Exception:
        pass
    return DEFAULT_LATEST_CUT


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
