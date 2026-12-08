from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path

import duckdb
from dbt.cli.main import dbtRunner

from ecommerce_ontology_core.db import get_conn
from ecommerce_ontology_core.settings import Settings, get_settings
from ecommerce_ontology_core.storage import StoragePort, get_storage

DBT_PROJECT_DIR = Path(__file__).resolve().parents[1] / "dbt_project"

GOLD_TABLES_BLOCK1 = [
    "gold_stock_vendible_cuts",
    "gold_cobertura_dias_cuts",
    "gold_reposicion_abierta_cuts",
    "gold_promociones_expuestas_cuts",
]

GOLD_TABLES_BLOCK3A = [
    "gold_reembolsos_shopify_cuts",
    "gold_buen_fin_mx_topline",
    "gold_buen_fin_mx_cohorts",
    "gold_caja_tesoreria_cuts",
    "gold_conciliacion_po_facturas_cuts",
]

GOLD_TABLES_BLOCK3B = [
    "gold_conciliacion_meta_nov",
    "gold_eventos_devolucion_cuts",
    "gold_consulta_soporte_pedido_cuts",
    "gold_stock_envejecido_cuts",
    "gold_auditoria_3pl_lineas",
    "gold_auditoria_3pl_resumen",
    "gold_embudo_cro_movil",
    "gold_afinidad_poscompra_v001",
    "gold_desempeno_pauta_cuts",
    "gold_resumen_ejecutivo_cuts",
    "gold_top_variantes_mtd_cuts",
]

DUCKDB_MACROS_SQL = """
CREATE OR REPLACE MACRO gold_stock_vendible(cut_ts_str) AS TABLE (
    WITH mv_agg AS (
        SELECT
            m.variant_id,
            m.pool_id,
            SUM(m.on_hand_delta) AS on_hand,
            SUM(m.committed_delta) AS committed,
            SUM(m.on_hand_delta) - SUM(m.committed_delta) AS available,
            MAX(m.extracted_at) AS freshness_at
        FROM stg_inventory_movements m
        WHERE m.known_at <= CAST(cut_ts_str AS TIMESTAMPTZ)
          AND m.extracted_at <= CAST(cut_ts_str AS TIMESTAMPTZ)
        GROUP BY m.variant_id, m.pool_id
    )
    SELECT
        cut_ts_str AS cut_t,
        a.variant_id,
        v.product_id,
        v.sku,
        v.title,
        v.asin,
        v.fnsku,
        v.amazon_mx_eligible,
        a.pool_id,
        a.on_hand,
        a.committed,
        a.available,
        strftime(timezone('UTC', a.freshness_at), '%Y-%m-%dT%H:%M:%SZ') AS freshness_at
    FROM mv_agg a
    JOIN stg_variant_mapping v ON v.variant_id = a.variant_id
);

CREATE OR REPLACE MACRO gold_cobertura_dias(cut_ts_str) AS TABLE (
    WITH st AS (
        SELECT * FROM gold_stock_vendible(cut_ts_str)
    ),
    sh AS (
        SELECT
            s.variant_id,
            s.pool_id,
            SUM(CASE WHEN s.route_id = 'AMZ-US' THEN s.quantity ELSE 0 END) AS shipments_7d_amz_us,
            SUM(CASE WHEN s.route_id = 'AMZ-MX-REMOTE' THEN s.quantity ELSE 0 END) AS shipments_7d_amz_mx,
            SUM(s.quantity) AS shipments_7d_total
        FROM stg_fba_shipments s
        WHERE s.known_at <= CAST(cut_ts_str AS TIMESTAMPTZ)
          AND s.extracted_at <= CAST(cut_ts_str AS TIMESTAMPTZ)
          AND CAST(timezone('UTC', s.effective_at) AS DATE) >= CAST(timezone('UTC', CAST(cut_ts_str AS TIMESTAMPTZ)) AS DATE) - INTERVAL 7 DAY
          AND CAST(timezone('UTC', s.effective_at) AS DATE) < CAST(timezone('UTC', CAST(cut_ts_str AS TIMESTAMPTZ)) AS DATE)
        GROUP BY s.variant_id, s.pool_id
    )
    SELECT
        st.cut_t,
        st.variant_id,
        st.sku,
        st.title,
        st.pool_id,
        st.on_hand,
        st.committed,
        st.available,
        COALESCE(sh.shipments_7d_amz_us, 0) AS shipments_7d_amz_us,
        COALESCE(sh.shipments_7d_amz_mx, 0) AS shipments_7d_amz_mx,
        COALESCE(sh.shipments_7d_total, 0) AS shipments_7d_total,
        CAST(COALESCE(sh.shipments_7d_total, 0) AS DOUBLE) / 7.0 AS daily_rate_7d,
        CASE
            WHEN COALESCE(sh.shipments_7d_total, 0) = 0 THEN NULL
            ELSE ROUND(CAST(st.available AS DOUBLE) / (CAST(sh.shipments_7d_total AS DOUBLE) / 7.0), 2)
        END AS coverage_days,
        CASE
            WHEN COALESCE(sh.shipments_7d_total, 0) = 0 THEN 'sin ritmo observable'
            ELSE 'ok'
        END AS coverage_status,
        st.freshness_at
    FROM st
    LEFT JOIN sh ON sh.variant_id = st.variant_id AND sh.pool_id = st.pool_id
);

CREATE OR REPLACE MACRO gold_reposicion_abierta(cut_ts_str) AS TABLE (
    WITH ranked AS (
        SELECT
            po.purchase_order_id,
            po.pool_id,
            po.variant_id,
            po.supplier_id,
            po.quantity,
            po.unit_cost_usd_cents,
            po.terms_days,
            strftime(timezone('UTC', po.ordered_at), '%Y-%m-%dT%H:%M:%SZ') AS ordered_at,
            strftime(timezone('UTC', po.expected_at), '%Y-%m-%dT%H:%M:%SZ') AS expected_at,
            po.status,
            strftime(timezone('UTC', po.known_at), '%Y-%m-%dT%H:%M:%SZ') AS known_at,
            strftime(timezone('UTC', po.extracted_at), '%Y-%m-%dT%H:%M:%SZ') AS extracted_at,
            po.source_path,
            po.source_row,
            ROW_NUMBER() OVER (
                PARTITION BY po.purchase_order_id
                ORDER BY po.known_at DESC, po.extracted_at DESC, po.source_row DESC
            ) AS rn
        FROM stg_purchase_orders po
        WHERE po.known_at <= CAST(cut_ts_str AS TIMESTAMPTZ)
          AND po.extracted_at <= CAST(cut_ts_str AS TIMESTAMPTZ)
    )
    SELECT
        cut_ts_str AS cut_t,
        r.purchase_order_id,
        r.pool_id,
        r.variant_id,
        v.sku,
        v.title,
        r.supplier_id,
        r.quantity,
        r.unit_cost_usd_cents,
        r.terms_days,
        r.ordered_at,
        r.expected_at,
        r.status,
        r.known_at,
        r.extracted_at,
        r.source_path,
        r.source_row
    FROM ranked r
    JOIN stg_variant_mapping v ON v.variant_id = r.variant_id
    WHERE r.rn = 1
);
"""


@dataclass
class GoldBuildSummary:
    duckdb_path: Path
    gold_tables: dict[str, int]


def get_duckdb_path(settings: Settings | None = None) -> Path:
    cfg = settings or get_settings()
    cache = cfg.resolve_cache_dir()
    cache.mkdir(parents=True, exist_ok=True)
    return cache / "brumaveta_gold.duckdb"


def build_gold_dbt(
    settings: Settings | None = None,
    storage: StoragePort | None = None,
    select: str | None = None,
    extra_gold_tables: list[str] | None = None,
) -> GoldBuildSummary:
    """Materialize Silver Parquet, execute dbt-duckdb models, install parameterized DuckDB macros, and publish Gold Parquet."""
    cfg = settings or get_settings()
    store = storage or get_storage(cfg)

    cache_root = cfg.resolve_cache_dir()
    cache_root.mkdir(parents=True, exist_ok=True)

    # Materialize all silver parquet files from StoragePort into local cache
    silver_paths = store.list_paths("silver")
    if not silver_paths:
        raise RuntimeError("No Silver Parquet datasets found in storage. Run silver build first.")
    for p in silver_paths:
        if p.endswith(".parquet"):
            store.materialize_to_local("silver", p, cache_root)

    silver_dir = (cache_root / "silver").resolve()
    duckdb_path = get_duckdb_path(cfg).resolve()

    prev_silver = os.environ.get("ECOM_ONTOLOGY_SILVER_DIR")
    prev_duck = os.environ.get("ECOM_ONTOLOGY_DUCKDB_PATH")
    os.environ["ECOM_ONTOLOGY_SILVER_DIR"] = silver_dir.as_posix()
    os.environ["ECOM_ONTOLOGY_DUCKDB_PATH"] = duckdb_path.as_posix()

    try:
        args = [
            "run",
            "--project-dir",
            str(DBT_PROJECT_DIR),
            "--profiles-dir",
            str(DBT_PROJECT_DIR),
        ]
        if select:
            args.extend(["--select", select])
        else:
            # Auto-exclude optional blocks whose silver parquet is not materialized yet
            excludes: list[str] = []
            if not (silver_dir / "shopify_orders.parquet").exists():
                excludes.append("tag:block3a")
            if not (silver_dir / "analytics_store_funnel_daily.parquet").exists():
                excludes.append("tag:block3b")
            if excludes:
                args.extend(["--exclude", *excludes])
        dbt = dbtRunner()
        res = dbt.invoke(args)
        if not res.success:
            raise RuntimeError(f"dbt run failed: {res.exception or res.result}")
        try:
            from dbt.adapters.duckdb.environments import LocalEnvironment
            LocalEnvironment.close_all_connections()
        except Exception:
            pass
    finally:
        if prev_silver is None:
            os.environ.pop("ECOM_ONTOLOGY_SILVER_DIR", None)
        else:
            os.environ["ECOM_ONTOLOGY_SILVER_DIR"] = prev_silver
        if prev_duck is None:
            os.environ.pop("ECOM_ONTOLOGY_DUCKDB_PATH", None)
        else:
            os.environ["ECOM_ONTOLOGY_DUCKDB_PATH"] = prev_duck

    # Register dynamic parameterized table macros and export Gold tables to Parquet -> StoragePort("gold")
    tables_to_export = list(GOLD_TABLES_BLOCK1) + list(GOLD_TABLES_BLOCK3A) + list(GOLD_TABLES_BLOCK3B)
    if extra_gold_tables:
        for t in extra_gold_tables:
            if t not in tables_to_export:
                tables_to_export.append(t)

    gold_export_dir = cache_root / "gold_export"
    gold_export_dir.mkdir(parents=True, exist_ok=True)

    gold_counts: dict[str, int] = {}
    con = duckdb.connect(str(duckdb_path))
    try:
        con.execute(DUCKDB_MACROS_SQL)
        existing_tables = {
            row[0]
            for row in con.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'"
            ).fetchall()
        }
        for tbl in tables_to_export:
            if tbl not in existing_tables:
                continue
            out_file = gold_export_dir / f"{tbl}.parquet"
            con.execute(
                f"COPY (SELECT * FROM {tbl}) TO '{out_file.as_posix()}' (FORMAT PARQUET, COMPRESSION SNAPPY)"
            )
            data = out_file.read_bytes()
            uri = store.write_bytes("gold", f"parquet/{tbl}.parquet", data)
            # Keep local read-cache synchronized with published Gold Parquet
            cached_pq = cache_root / "gold" / "parquet" / f"{tbl}.parquet"
            cached_pq.parent.mkdir(parents=True, exist_ok=True)
            cached_pq.write_bytes(data)
            row_count = int(con.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
            sha = hashlib.sha256(data).hexdigest()
            gold_counts[tbl] = row_count
            with get_conn(cfg) as pg:
                with pg.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO catalog.published_datasets (
                            layer, dataset_name, version, cut_t, storage_uri, row_count, sha256
                        )
                        VALUES ('gold', %s, 'v1', 'all', %s, %s, %s)
                        ON CONFLICT (layer, dataset_name, cut_t) DO UPDATE SET
                            storage_uri = EXCLUDED.storage_uri,
                            row_count = EXCLUDED.row_count,
                            sha256 = EXCLUDED.sha256,
                            published_at = NOW()
                        """,
                        (tbl, uri, row_count, sha),
                    )
    finally:
        con.close()

    return GoldBuildSummary(duckdb_path=duckdb_path, gold_tables=gold_counts)
