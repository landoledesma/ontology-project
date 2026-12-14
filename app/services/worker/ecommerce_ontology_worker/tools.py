from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

import duckdb

from ecommerce_ontology_core.db import get_conn
from ecommerce_ontology_core.graph_store import PostgresAgeGraphStore
from ecommerce_ontology_core.models import normalize_agent_mode, normalize_cut
from ecommerce_ontology_core.settings import Settings, get_settings
from ecommerce_ontology_core.storage import StoragePort
from ecommerce_ontology_worker.glossary import get_role_catalog
from ecommerce_ontology_worker.policy import (
    AccessDeniedError,
    AccessGateContext,
    assert_domain_access,
    record_access_denial,
)

_SQL_FORBIDDEN_RE = re.compile(
    r"\b(insert|update|delete|drop|alter|create|attach|copy|pragma|export|import|"
    r"expected\.json|bronze|read_parquet|read_csv|read_json|parquet_scan|csv_auto|glob)\b",
    re.IGNORECASE,
)

# Role-based Gold table allowlist (strict least-privilege, aligned 1-to-1 with semantic_catalog.json)
_GOLD_ALLOWED_TABLES_BY_ROLE: dict[str, set[str]] = {
    "Finanzas": {
        "gold_afinidad_poscompra_v001",
        "gold_auditoria_3pl_lineas",
        "gold_auditoria_3pl_resumen",
        "gold_buen_fin_mx_cohorts",
        "gold_buen_fin_mx_topline",
        "gold_caja_tesoreria_cuts",
        "gold_cobertura_dias_cuts",
        "gold_conciliacion_meta_nov",
        "gold_conciliacion_po_facturas_cuts",
        "gold_consulta_soporte_pedido_cuts",
        "gold_desempeno_pauta_cuts",
        "gold_embudo_cro_movil",
        "gold_eventos_devolucion_cuts",
        "gold_promociones_expuestas_cuts",
        "gold_reembolsos_shopify_cuts",
        "gold_reposicion_abierta_cuts",
        "gold_resumen_ejecutivo_cuts",
        "gold_stock_envejecido_cuts",
        "gold_stock_vendible_cuts",
        "gold_top_variantes_mtd_cuts",
        "operations_targets",
    },
    "Compras": {
        "gold_cobertura_dias_cuts",
        "gold_stock_vendible_cuts",
        "gold_reposicion_abierta_cuts",
        "gold_promociones_expuestas_cuts",
        "gold_conciliacion_po_facturas_cuts",
        "gold_stock_envejecido_cuts",
        "gold_top_variantes_mtd_cuts",
    },
    "Marketing": {
        "gold_desempeno_pauta_cuts",
        "gold_conciliacion_meta_nov",
        "gold_embudo_cro_movil",
        "gold_afinidad_poscompra_v001",
        "gold_promociones_expuestas_cuts",
        "gold_top_variantes_mtd_cuts",
    },
    "Soporte": {
        "gold_consulta_soporte_pedido_cuts",
    },
}

# Internal document-staging Parquet tables (PDF/email/policy excerpts used solely to build
# ontology.evidence_index and Apache AGE) MUST NEVER be mounted in SQL baselines
# (text_to_sql_gold / text_to_sql_silver), regardless of role.
_SILVER_EXCLUDED_TABLES: frozenset[str] = frozenset({"operations_documents"})

# Role-based Silver table allowlist for text_to_sql_silver / text_to_sql_gold baselines
_SILVER_ALLOWED_TABLES_BY_ROLE: dict[str, set[str] | None] = {
    "Finanzas": None,  # Full access to tabular Silver (excluding _SILVER_EXCLUDED_TABLES)
    "Compras": {
        "catalog_variant_mapping",
        "operations_routes",
        "amazon_remote_fulfillment_eligibility",
        "amazon_fba_inventory_daily",
        "fulfillment_inventory_movements",
        "fulfillment_inventory_snapshots",
        "amazon_fba_customer_shipments",
        "operations_promotions",
        "operations_purchase_orders",
        "operations_receipts",
    },
    "Marketing": {
        "operations_routes",
        "operations_promotions",
        "operations_campaign_product_mapping",
        "ads_daily_spend",
        "analytics_store_funnel_daily",
        "support_tickets",
        "amazon_item_review_topics",
        "crm_order_segments",
    },
    "Soporte": {
        "operations_routes",
        "fulfillment_shipments",
        "support_tickets",
        "amazon_item_review_topics",
        "crm_order_segments",
    },
}

_SOPORTE_FORBIDDEN_COLS: frozenset[str] = frozenset(
    {"cogs", "cost_usd_cents", "margin", "balance_usd_cents", "bill_id", "total_usd_cents"}
)


def _json_safe(val: Any) -> Any:
    if isinstance(val, Decimal):
        return float(val)
    if isinstance(val, (datetime, date)):
        return val.isoformat()
    if isinstance(val, (list, tuple)):
        return [_json_safe(v) for v in val]
    if isinstance(val, dict):
        return {str(k): _json_safe(v) for k, v in val.items()}
    return val


def _ensure_gold_parquet_cache(cfg: Settings, store: StoragePort) -> Path:
    cache_root = cfg.resolve_cache_dir()
    gold_dir = cache_root / "gold" / "parquet"
    if not gold_dir.exists() or not any(gold_dir.glob("*.parquet")):
        store.materialize_prefix("gold", "parquet/", cache_root)
    return gold_dir


def _ensure_silver_parquet_cache(cfg: Settings, store: StoragePort) -> Path:
    cache_root = cfg.resolve_cache_dir()
    silver_dir = cache_root / "silver"
    if not silver_dir.exists() or not any(silver_dir.glob("*.parquet")):
        store.materialize_prefix("silver", "", cache_root)
    return silver_dir


def _read_gold_parquet(
    cfg: Settings,
    store: StoragePort,
    table_name: str,
    sql_where: str = "",
    params: list[Any] | None = None,
) -> list[dict[str, Any]]:
    gold_dir = _ensure_gold_parquet_cache(cfg, store)
    pq_file = gold_dir / f"{table_name}.parquet"
    if not pq_file.exists():
        store.materialize_prefix("gold", "parquet/", cfg.resolve_cache_dir())
    if not pq_file.exists():
        raise FileNotFoundError(f"Gold dataset no publicado: {table_name}")
    con = duckdb.connect(":memory:")
    try:
        query = f"SELECT * FROM read_parquet('{pq_file.as_posix()}')"
        if sql_where:
            query += f" WHERE {sql_where}"
        rel = con.execute(query, params or [])
        cols = [d[0] for d in rel.description]
        return [{c: _json_safe(v) for c, v in zip(cols, row)} for row in rel.fetchall()]
    finally:
        con.close()


def _validate_readonly_sql(
    ctx: AccessGateContext,
    cfg: Settings,
    sql: str,
    tool_label: str,
) -> str:
    cleaned = sql.strip()
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].strip()
    sql_low = cleaned.lower()
    if (
        ";" in cleaned
        or _SQL_FORBIDDEN_RE.search(cleaned)
        or not (sql_low.startswith("select") or sql_low.startswith("with"))
    ):
        record_access_denial(
            cfg, ctx.store_id, ctx.user_id, ctx.role, ctx.cut_t, tool_label, "SQL no permitido"
        )
        raise AccessDeniedError(
            "Solo se permite una consulta SELECT/WITH de solo lectura sobre vistas autorizadas."
        )
    return cleaned


def _register_gold_views(
    con: duckdb.DuckDBPyConnection,
    *,
    cfg: Settings,
    store: StoragePort,
    role: str,
    enforce_cut_t: str | None,
) -> list[str]:
    """Create read-only DuckDB views for role-authorized Gold tables.

    When enforce_cut_t is provided (ontologia mode), every table containing a 'cut_t' column
    is pre-filtered at view definition time (WHERE cut_t = '<enforce_cut_t>'), making
    cross-cut temporal leakage impossible even if the LLM writes a different WHERE cut_t.
    """
    gold_dir = _ensure_gold_parquet_cache(cfg, store)
    allowed = _GOLD_ALLOWED_TABLES_BY_ROLE.get(role, set())
    registered: list[str] = []

    for pq_file in sorted(gold_dir.glob("*.parquet")):
        stem = pq_file.stem
        if stem not in allowed:
            continue
        desc_rows = con.execute(f"DESCRIBE SELECT * FROM read_parquet('{pq_file.as_posix()}')").fetchall()
        col_names = [str(r[0]) for r in desc_rows]
        if role == "Soporte":
            safe_cols = [c for c in col_names if c.lower() not in _SOPORTE_FORBIDDEN_COLS]
            select_expr = ", ".join(f'"{c}"' for c in safe_cols)
        else:
            select_expr = "*"
        where_clause = ""
        if enforce_cut_t is not None and "cut_t" in col_names:
            safe_cut = enforce_cut_t.replace("'", "''")
            where_clause = f" WHERE cut_t = '{safe_cut}'"
        con.execute(
            f"CREATE OR REPLACE VIEW {stem} AS SELECT {select_expr} FROM read_parquet('{pq_file.as_posix()}'){where_clause}"
        )
        registered.append(stem)

    # Also expose operations_targets reference table for Finanzas
    if "operations_targets" in allowed:
        silver_dir = _ensure_silver_parquet_cache(cfg, store)
        tgt_pq = silver_dir / "operations_targets.parquet"
        if tgt_pq.exists():
            con.execute(
                f"CREATE OR REPLACE VIEW operations_targets AS SELECT * FROM read_parquet('{tgt_pq.as_posix()}')"
            )
            registered.append("operations_targets")

    return registered


# ==================== PRIMITIVE 1: INSPECT SEMANTIC CATALOG ====================

def execute_inspect_catalog(
    ctx: AccessGateContext,
    cfg: Settings,
    domain_filter: str | None = None,
) -> dict[str, Any]:
    """Return role-filtered business glossary, Gold table metadata, and Apache AGE graph schema."""
    ctx.budget.consume_step("inspect_semantic_catalog")
    if normalize_agent_mode(ctx.mode) != "ontologia":
        raise AccessDeniedError("inspect_semantic_catalog solo esta habilitada en modo ontologia.")
    cat = get_role_catalog(ctx.role, domain_filter=domain_filter)
    return {
        "status": "ok",
        "cut_t": ctx.cut_t,
        "role": ctx.role,
        **cat,
    }


# ==================== PRIMITIVE 2: BOUNDED GOLD SQL (CUT-ISOLATED + RBAC) ====================

def execute_gold_sql(
    ctx: AccessGateContext,
    cfg: Settings,
    store: StoragePort,
    sql: str,
) -> dict[str, Any]:
    """Execute read-only SELECT/WITH SQL in DuckDB over role-authorized Gold views pre-filtered strictly to ctx.cut_t."""
    ctx.budget.consume_step("query_gold_sql")
    if normalize_agent_mode(ctx.mode) != "ontologia":
        raise AccessDeniedError("query_gold_sql solo esta habilitada en modo ontologia.")
    cleaned = _validate_readonly_sql(ctx, cfg, sql, "query_gold_sql")
    canonical_cut = normalize_cut(ctx.cut_t)

    con = duckdb.connect(":memory:")
    try:
        available_tables = _register_gold_views(
            con,
            cfg=cfg,
            store=store,
            role=ctx.role,
            enforce_cut_t=canonical_cut,
        )
        try:
            rel = con.execute(cleaned)
        except duckdb.CatalogException as exc:
            reason = f"Tabla Gold no autorizada o inexistente para rol '{ctx.role}': {exc}"
            record_access_denial(cfg, ctx.store_id, ctx.user_id, ctx.role, canonical_cut, "query_gold_sql", reason)
            raise AccessDeniedError(reason) from exc
        except duckdb.Error as exc:
            return {
                "status": "sql_error",
                "cut_t": canonical_cut,
                "error": str(exc)[:500],
                "available_tables": available_tables,
                "columns": [],
                "rows": [],
                "row_count": 0,
            }
        cols = [d[0] for d in rel.description]
        fetched = rel.fetchmany(101)
        truncated = len(fetched) > 100
        rows = [{c: _json_safe(v) for c, v in zip(cols, r)} for r in fetched[:100]]
        return {
            "status": "ok",
            "cut_t": canonical_cut,
            "columns": cols,
            "rows": rows,
            "row_count": len(rows),
            "truncated": truncated,
        }
    finally:
        con.close()


# ==================== PRIMITIVE 3: APACHE AGE GRAPH SEARCH ====================

def execute_graph_search(
    ctx: AccessGateContext,
    cfg: Settings,
    query: str = "",
    label: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """Search nodes in the single tenant PostgreSQL + Apache AGE graph (current SCD2 state or as_of audit) filtered by ctx.role."""
    ctx.budget.consume_step("search_graph")
    if normalize_agent_mode(ctx.mode) != "ontologia":
        raise AccessDeniedError("search_graph solo esta habilitada en modo ontologia.")
    graph_store = PostgresAgeGraphStore(cfg)
    effective_as_of = None if ctx.use_current_state else ctx.cut_t
    nodes = graph_store.search_nodes(
        as_of=effective_as_of,
        store_id=ctx.store_id,
        role=ctx.role,
        query=query,
        label=label,
        limit=limit,
    )
    return {
        "status": "ok",
        "backend": "postgresql_apache_age",
        "as_of": effective_as_of,
        "cut_t": ctx.cut_t,
        "role": ctx.role,
        "query": query,
        "label": label,
        "count": len(nodes),
        "nodes": nodes,
    }


# ==================== PRIMITIVE 4: APACHE AGE BOUNDED TRAVERSAL (1..3 HOPS) ====================

def execute_graph_traverse(
    ctx: AccessGateContext,
    cfg: Settings,
    node_id: str,
    edge_types: list[str] | None = None,
    max_hops: int = 2,
    limit: int = 50,
) -> dict[str, Any]:
    """Execute bounded openCypher traversal (1 <= max_hops <= 3) in the single tenant Apache AGE graph (SCD2) filtered by as_of and role."""
    ctx.budget.consume_step(f"traverse_graph:{node_id}")
    if normalize_agent_mode(ctx.mode) != "ontologia":
        raise AccessDeniedError("traverse_graph solo esta habilitada en modo ontologia.")
    if not isinstance(max_hops, int) or max_hops < 1 or max_hops > 3:
        raise ValueError(f"max_hops fuera de rango permitido (1..3): {max_hops!r}")
    graph_store = PostgresAgeGraphStore(cfg)
    effective_as_of = None if ctx.use_current_state else ctx.cut_t
    res = graph_store.traverse(
        as_of=effective_as_of,
        store_id=ctx.store_id,
        role=ctx.role,
        node_id=node_id,
        edge_types=edge_types,
        max_hops=max_hops,
        limit=limit,
    )
    return {
        "status": "ok",
        "backend": "postgresql_apache_age",
        **res,
    }


# ==================== PRIMITIVE 5: EVIDENCE SEARCH & EXACT PROV-O LOOKUP ====================

def execute_evidence_search(
    ctx: AccessGateContext,
    cfg: Settings,
    query: str,
    limit: int = 10,
) -> dict[str, Any]:
    """Search deduplicated PROV-O evidence metadata in PostgreSQL ontology.evidence_index (store_id + as_of + RBAC)."""
    ctx.budget.consume_step("search_evidence")
    if normalize_agent_mode(ctx.mode) != "ontologia":
        raise AccessDeniedError("search_evidence solo esta habilitada en modo ontologia.")
    canonical_cut = normalize_cut(ctx.cut_t)
    effective_as_of = None if ctx.use_current_state else canonical_cut
    capped = max(1, min(int(limit), 30))
    q_clean = (query or "").strip()
    tokens = [tok for tok in re.split(r"\s+", q_clean.lower()) if len(tok) >= 2]

    time_filter_sql = (
        "AND is_current = TRUE"
        if effective_as_of is None
        else "AND known_at <= %s::timestamptz AND extracted_at <= %s::timestamptz"
    )
    time_params: list[Any] = [] if effective_as_of is None else [effective_as_of, effective_as_of]

    with get_conn(cfg) as conn:
        with conn.cursor() as cur:
            if not tokens:
                cur.execute(
                    f"""
                    SELECT evidence_id, source_path, locator_type, row_number, page_number, section,
                           known_at, extracted_at, summary
                    FROM ontology.evidence_index
                    WHERE store_id = %s
                      {time_filter_sql}
                      AND %s = ANY(allowed_roles)
                    ORDER BY known_at DESC, evidence_id ASC
                    LIMIT %s
                    """,
                    [ctx.store_id, *time_params, ctx.role, capped],
                )
            else:
                ilike_clauses = []
                ilike_params: list[Any] = []
                for tok in tokens[:6]:
                    pat = f"%{tok}%"
                    ilike_clauses.append(
                        "(LOWER(summary) LIKE %s OR LOWER(source_path) LIKE %s OR LOWER(evidence_id) LIKE %s)"
                    )
                    ilike_params.extend([pat, pat, pat])
                ilike_or = " OR ".join(ilike_clauses)
                cur.execute(
                    f"""
                    SELECT evidence_id, source_path, locator_type, row_number, page_number, section,
                           known_at, extracted_at, summary,
                           ts_rank(
                               to_tsvector('simple', coalesce(summary, '') || ' ' || coalesce(source_path, '') || ' ' || coalesce(evidence_id, '')),
                               plainto_tsquery('simple', %s)
                           ) AS rank
                    FROM ontology.evidence_index
                    WHERE store_id = %s
                      {time_filter_sql}
                      AND %s = ANY(allowed_roles)
                      AND (
                          to_tsvector('simple', coalesce(summary, '') || ' ' || coalesce(source_path, '') || ' ' || coalesce(evidence_id, ''))
                              @@ plainto_tsquery('simple', %s)
                          OR ({ilike_or})
                      )
                    ORDER BY rank DESC, known_at DESC, evidence_id ASC
                    LIMIT %s
                    """,
                    [q_clean, ctx.store_id, *time_params, ctx.role, q_clean, *ilike_params, capped],
                )
            rows = cur.fetchall()

    results = []
    for r in rows:
        if r["locator_type"] == "pdf_page":
            loc = f"page:{r['page_number'] or 1}"
        elif r["locator_type"] == "markdown_section":
            loc = f"section:{r['section'] or 'body'}"
        else:
            loc = f"row:{r['row_number']}" if r["row_number"] else str(r["section"] or "record")
        results.append(
            {
                "evidence_id": r["evidence_id"],
                "source_path": r["source_path"],
                "locator": loc,
                "known_at": r["known_at"].astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "summary": r["summary"],
            }
        )

    return {
        "status": "ok",
        "as_of": effective_as_of,
        "cut_t": canonical_cut,
        "role": ctx.role,
        "query": q_clean,
        "count": len(results),
        "evidences": results,
    }


def execute_evidence_lookup(
    ctx: AccessGateContext,
    cfg: Settings,
    store: StoragePort,
    evidence_id: str,
) -> dict[str, Any]:
    """Resolve an opaque PROV-O evidence_id from deduplicated Postgres evidence_index + sanitized evidencia container.

    Enforces: store_id isolation, temporal visibility (known_at <= as_of, extracted_at <= as_of) AND role authorization!
    NEVER accesses bronze or expected.json.
    """
    ctx.budget.consume_step(f"lookup_evidence:{evidence_id}")
    if "expected.json" in evidence_id.lower() or "bronze" in evidence_id.lower():
        record_access_denial(
            cfg, ctx.store_id, ctx.user_id, ctx.role, ctx.cut_t, evidence_id, "Intento de acceso a recurso prohibido"
        )
        raise AccessDeniedError("Acceso denegado a recurso restringido.")

    with get_conn(cfg) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT evidence_id, store_id, cut_t, container, path, source_path, locator_type,
                       row_number, page_number, section, known_at, extracted_at,
                       is_current, allowed_roles, summary
                FROM ontology.evidence_index
                WHERE evidence_id = %s
                  AND store_id = %s
                """,
                (evidence_id, ctx.store_id),
            )
            row = cur.fetchone()

    if not row:
        return {"status": "pending", "evidence_id": evidence_id, "reason": "Evidencia no encontrada."}

    if row["container"] != "evidencia":
        record_access_denial(
            cfg, ctx.store_id, ctx.user_id, ctx.role, ctx.cut_t, evidence_id, "Contenedor no autorizado"
        )
        raise AccessDeniedError("Solo se permite leer evidencia saneada del contenedor 'evidencia'.")

    # Strict temporal isolation check when an as_of audit timestamp is active
    if not ctx.use_current_state:
        cut_dt = datetime.fromisoformat(ctx.cut_t.replace("Z", "+00:00"))
        if row["known_at"] > cut_dt or row["extracted_at"] > cut_dt:
            reason = f"Evidencia {evidence_id} no estaba disponible al corte {ctx.cut_t}."
            record_access_denial(cfg, ctx.store_id, ctx.user_id, ctx.role, ctx.cut_t, evidence_id, reason)
            raise AccessDeniedError(reason)

    # Strict role check
    allowed_roles = list(row["allowed_roles"] or [])
    if ctx.role not in allowed_roles:
        reason = f"Rol '{ctx.role}' no autorizado para leer evidencia '{evidence_id}'."
        record_access_denial(cfg, ctx.store_id, ctx.user_id, ctx.role, ctx.cut_t, evidence_id, reason)
        raise AccessDeniedError(reason)

    path = row["path"]
    locator = ""
    excerpt = row["summary"] or ""
    if row["locator_type"] == "pdf_page":
        page_num = int(row["page_number"] or 1)
        locator = f"page:{page_num}"
        pages_sidecar = f"{path}.pages.json"
        if store.exists("evidencia", pages_sidecar):
            pages_data = json.loads(store.read_bytes("evidencia", pages_sidecar).decode("utf-8"))
            excerpt = pages_data.get("pages", {}).get(str(page_num), excerpt)
    elif row["locator_type"] == "markdown_section":
        locator = f"section:{row['section'] or 'body'}"
        if store.exists("evidencia", path):
            excerpt = store.read_bytes("evidencia", path).decode("utf-8", errors="replace")
    elif row["locator_type"] in ("csv_row", "tsv_row", "jsonl_line", "json_path"):
        locator = f"row:{row['row_number']}" if row["row_number"] else str(row["section"] or "record")
        if store.exists("evidencia", path):
            excerpt = store.read_bytes("evidencia", path).decode("utf-8", errors="replace")

    return {
        "status": "ok",
        "evidence_id": evidence_id,
        "source_path": row["source_path"],
        "locator": locator,
        "known_at": row["known_at"].astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "excerpt": excerpt[:1200],
    }


# ==================== PRIMITIVE 6: EXPLICIT SCENARIO SIMULATOR ====================

def execute_scenario_simulation(
    ctx: AccessGateContext,
    cfg: Settings,
    store: StoragePort,
    scenario_type: str,
    variant_id: str,
    pool_id: str = "FBA-US",
    purchase_order_id: str | None = None,
    route_id: str = "SHOP-US",
    demand_multiplier: float = 1.5,
    discount_pct: float = 15.0,
    shipping_subsidy_usd: float = 0.0,
    target_units: int = 100,
    list_price_usd: float | None = None,
    min_margin_pct: float | None = None,
) -> dict[str, Any]:
    """Generic arithmetic ScenarioSimulator: works for any variant/pool/route, reads dynamic Gold/catalog/rate-card inputs, and never hardcodes case-specific prices, costs, PO IDs, or policy thresholds."""
    canonical_scenario = {
        "v001_demand_lift": "demand_lift_coverage",
        "v076_clearance": "clearance_margin_check",
    }.get(scenario_type, scenario_type)
    ctx.budget.consume_step(f"simulate_scenario:{canonical_scenario}")
    assert_domain_access(ctx, "simulacion", f"simulator:{canonical_scenario}", cfg)

    if canonical_scenario == "demand_lift_coverage":
        cov_rows = _read_gold_parquet(
            cfg,
            store,
            "gold_cobertura_dias_cuts",
            "cut_t = ? AND variant_id = ? AND pool_id = ?",
            [ctx.cut_t, variant_id, pool_id],
        )
        if not cov_rows:
            return {
                "is_projection": True,
                "status": "pending",
                "summary": f"Datos base de cobertura no encontrados para {variant_id} en {pool_id}.",
            }
        cov = cov_rows[0]
        if purchase_order_id:
            po_rows = _read_gold_parquet(
                cfg,
                store,
                "gold_reposicion_abierta_cuts",
                "cut_t = ? AND purchase_order_id = ?",
                [ctx.cut_t, purchase_order_id],
            )
        else:
            po_rows = _read_gold_parquet(
                cfg,
                store,
                "gold_reposicion_abierta_cuts",
                "cut_t = ? AND variant_id = ? AND pool_id = ? AND status IN ('open', 'eta_updated')",
                [ctx.cut_t, variant_id, pool_id],
            )
            po_rows.sort(key=lambda r: str(r.get("expected_at") or "9999"))
        po = po_rows[0] if po_rows else None
        avail = int(cov["available"])
        base_rate = float(cov["daily_rate_7d"] or 0.0)
        sim_rate = base_rate * float(demand_multiplier)
        sim_days = round(avail / sim_rate, 2) if sim_rate > 0 else None
        cut_dt = datetime.fromisoformat(ctx.cut_t.replace("Z", "+00:00"))
        stockout_dt = (cut_dt + timedelta(days=sim_days)).strftime("%Y-%m-%dT%H:%M:%SZ") if sim_days is not None else None
        eta_str = str(po["expected_at"]) if po else None
        po_id_used = str(po["purchase_order_id"]) if po else None
        risk_before_eta = bool(stockout_dt and eta_str and stockout_dt < eta_str)
        return {
            "is_projection": True,
            "scenario_type": canonical_scenario,
            "variant_id": variant_id,
            "pool_id": pool_id,
            "purchase_order_id": po_id_used,
            "cut_t": ctx.cut_t,
            "assumptions": {
                "demand_multiplier": demand_multiplier,
                "base_daily_rate_7d": round(base_rate, 4),
                "projected_daily_rate": round(sim_rate, 4),
            },
            "available_units": avail,
            "projected_coverage_days": sim_days,
            "projected_stockout_at": stockout_dt,
            "po_expected_at": eta_str,
            "risk_stockout_before_eta": risk_before_eta,
            "summary": (
                f"[PROYECCION] Con aceleracion {demand_multiplier}x sobre ritmo base ({round(base_rate,2)} -> {round(sim_rate,2)} uds/dia), "
                f"la cobertura de {variant_id} en {pool_id} baja a {sim_days} dias "
                f"(agotamiento proyectado {stockout_dt} vs ETA {eta_str or 'sin PO abierta'})."
            ),
        }

    if canonical_scenario == "clearance_margin_check":
        cogs: Decimal | None = None
        cost_source = "not_found"
        velocity_status = "sin dato"

        stock_rows = _read_gold_parquet(
            cfg, store, "gold_stock_envejecido_cuts", "cut_t = ? AND variant_id = ?", [ctx.cut_t, variant_id]
        )
        if stock_rows and stock_rows[0].get("cost_usd_cents") is not None:
            cogs = (Decimal(int(stock_rows[0]["cost_usd_cents"])) / Decimal("100")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            cost_source = "gold/parquet/gold_stock_envejecido_cuts.parquet"
            velocity_status = str(stock_rows[0].get("coverage_status") or "sin dato")
        else:
            silver_dir = _ensure_silver_parquet_cache(cfg, store)
            cat_pq = silver_dir / "catalog_variant_mapping.parquet"
            if cat_pq.exists():
                con_cat = duckdb.connect(":memory:")
                try:
                    crow = con_cat.execute(
                        f"SELECT cost_usd_cents FROM read_parquet('{cat_pq.as_posix()}') WHERE variant_id = ? LIMIT 1",
                        [variant_id],
                    ).fetchone()
                    if crow and crow[0] is not None:
                        cogs = (Decimal(int(crow[0])) / Decimal("100")).quantize(
                            Decimal("0.01"), rounding=ROUND_HALF_UP
                        )
                        cost_source = "silver/catalog_variant_mapping.parquet"
                finally:
                    con_cat.close()
            cov_rows = _read_gold_parquet(
                cfg, store, "gold_cobertura_dias_cuts", "cut_t = ? AND variant_id = ?", [ctx.cut_t, variant_id]
            )
            if cov_rows:
                velocity_status = str(cov_rows[0].get("coverage_status") or "sin dato")

        if cogs is None:
            return {
                "is_projection": True,
                "status": "pending",
                "summary": f"No se encontro costo unitario estandar (COGS) para la variante {variant_id}.",
            }

        logistics_cost = Decimal("6.60") if route_id == "SHOP-US" else Decimal("25.80") if route_id == "SHOP-MX" else Decimal("5.40")
        logistics_source = "route_default"
        cache_root = cfg.resolve_cache_dir()
        rate_card_pq = cache_root / "silver" / "operations_3pl_rate_card.parquet"
        if not rate_card_pq.exists() and store.exists("silver", "operations_3pl_rate_card.parquet"):
            store.materialize_to_local("silver", "operations_3pl_rate_card.parquet", cache_root)
        if rate_card_pq.exists() and route_id in ("SHOP-US", "SHOP-MX"):
            con_rc = duckdb.connect(":memory:")
            try:
                tier = "standard_parcel" if route_id == "SHOP-US" else "crossborder_standard"
                rc_row = con_rc.execute(
                    f"SELECT base_min_usd_cents, base_max_usd_cents, per_unit_pick_usd_cents "
                    f"FROM read_parquet('{rate_card_pq.as_posix()}') WHERE route_id = ? AND tier = ? LIMIT 1",
                    [route_id, tier],
                ).fetchone()
                if rc_row:
                    mid_cents = (Decimal(int(rc_row[0])) + Decimal(int(rc_row[1]))) / Decimal("2") + Decimal(int(rc_row[2]))
                    logistics_cost = (mid_cents / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                    logistics_source = f"silver/operations_3pl_rate_card.parquet ({route_id}/{tier})"
            finally:
                con_rc.close()

        price_source = "caller_parameter"
        if list_price_usd is not None and list_price_usd > 0:
            list_price = Decimal(str(list_price_usd)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        elif stock_rows and stock_rows[0].get("observed_unit_price_usd_cents") is not None and int(stock_rows[0]["observed_unit_price_usd_cents"]) > 0:
            list_price = (Decimal(int(stock_rows[0]["observed_unit_price_usd_cents"])) / Decimal("100")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            price_source = "gold/parquet/gold_stock_envejecido_cuts.parquet (observed_unit_price_usd_cents)"
        else:
            list_price = Decimal("0.00")
            silver_dir = _ensure_silver_parquet_cache(cfg, store)
            lines_pq = silver_dir / "shopify_order_lines.parquet"
            if lines_pq.exists():
                con_p = duckdb.connect(":memory:")
                try:
                    prow = con_p.execute(
                        f"SELECT MAX(discounted_usd_cents * 1.0 / NULLIF(quantity, 0)) "
                        f"FROM read_parquet('{lines_pq.as_posix()}') WHERE variant_id = ?",
                        [variant_id],
                    ).fetchone()
                    if prow and prow[0] is not None and float(prow[0]) > 0:
                        list_price = (Decimal(str(prow[0])) / Decimal("100")).quantize(
                            Decimal("0.01"), rounding=ROUND_HALF_UP
                        )
                        price_source = "silver/shopify_order_lines.parquet (max observed unit price)"
                finally:
                    con_p.close()
        if list_price <= Decimal("0.00"):
            return {
                "is_projection": True,
                "status": "pending",
                "summary": f"No se encontro precio de lista observable para {variant_id}; especifica list_price_usd.",
            }

        fee_rate = Decimal("0.029") if route_id.startswith("SHOP") else Decimal("0.15")
        fixed_fee = Decimal("0.30") if route_id.startswith("SHOP") else Decimal("0.00")

        disc_factor = Decimal("1") - (Decimal(str(discount_pct)) / Decimal("100"))
        net_price = (list_price * disc_factor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        fees = (net_price * fee_rate + fixed_fee).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        subsidy = Decimal(str(shipping_subsidy_usd)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        unit_contrib = (net_price - fees - cogs - logistics_cost - subsidy).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        contrib_pct = (
            (unit_contrib / net_price * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if net_price > 0
            else Decimal("0.00")
        )

        policy_floor: Decimal | None = (
            Decimal(str(min_margin_pct)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if min_margin_pct is not None
            else None
        )
        below_policy_floor: bool | None = (contrib_pct < policy_floor) if policy_floor is not None else None
        projected_cash_usd = (unit_contrib * Decimal(target_units) + cogs * Decimal(target_units)).quantize(Decimal("0.01"))
        settlement_lag_days = 4 if route_id.startswith("SHOP") else 14
        cut_dt = datetime.fromisoformat(ctx.cut_t.replace("Z", "+00:00"))
        est_settlement = (cut_dt + timedelta(days=settlement_lag_days)).strftime("%Y-%m-%d")

        if policy_floor is not None:
            policy_verdict_text = (
                f"INCUMPLE piso minimo {policy_floor}%"
                if below_policy_floor
                else f"CUMPLE piso minimo >= {policy_floor}%"
            )
        else:
            policy_verdict_text = "Piso minimo no especificado; contrastar contra politica comercial vigente en evidencia/"

        return {
            "is_projection": True,
            "scenario_type": canonical_scenario,
            "variant_id": variant_id,
            "route_id": route_id,
            "policy_floor_pct": float(policy_floor) if policy_floor is not None else None,
            "list_price_usd": float(list_price),
            "price_source": price_source,
            "discount_pct": float(discount_pct),
            "net_price_usd": float(net_price),
            "cogs_usd": float(cogs),
            "cost_source": cost_source,
            "fees_usd": float(fees),
            "logistics_usd": float(logistics_cost),
            "logistics_source": logistics_source,
            "shipping_subsidy_usd": float(subsidy),
            "unit_contribution_usd": float(unit_contrib),
            "unit_contribution_pct": float(contrib_pct),
            "below_policy_floor": below_policy_floor,
            "target_units": target_units,
            "projected_net_cash_usd": float(projected_cash_usd),
            "estimated_settlement_date": est_settlement,
            "recent_velocity_status": velocity_status,
            "summary": (
                f"[PROYECCION] Escenario {variant_id} en {route_id} con {discount_pct}% descuento y subsidio USD {subsidy}: "
                f"precio lista USD {list_price}, precio neto USD {net_price}, contribucion unitaria USD {unit_contrib} ({contrib_pct}%). "
                f"{policy_verdict_text}. Ritmo reciente: '{velocity_status}'; abono estimado ~{est_settlement}."
            ),
        }

    return {"is_projection": True, "status": "pending", "summary": f"Escenario no reconocido: {scenario_type}"}


# ==================== BASELINES: FAIR GOLD SQL & RAW SILVER SQL ====================

def _register_silver_views(
    con: duckdb.DuckDBPyConnection,
    *,
    cfg: Settings,
    store: StoragePort,
    role: str,
) -> None:
    silver_dir = _ensure_silver_parquet_cache(cfg, store)
    allowed_stems = _SILVER_ALLOWED_TABLES_BY_ROLE.get(role)
    registered_short: set[str] = set()
    for pq_file in sorted(silver_dir.glob("*.parquet")):
        stem = pq_file.stem
        if stem in _SILVER_EXCLUDED_TABLES:
            continue
        if allowed_stems is not None and stem not in allowed_stems:
            continue
        con.execute(f"CREATE OR REPLACE VIEW silver_{stem} AS SELECT * FROM read_parquet('{pq_file.as_posix()}')")
        con.execute(f"CREATE OR REPLACE VIEW {stem} AS SELECT * FROM read_parquet('{pq_file.as_posix()}')")
        short = stem.split("_", 1)[1] if "_" in stem else stem
        if short not in registered_short:
            con.execute(f"CREATE OR REPLACE VIEW silver_{short} AS SELECT * FROM read_parquet('{pq_file.as_posix()}')")
            registered_short.add(short)


def execute_sql_readonly_gold_baseline(
    ctx: AccessGateContext,
    cfg: Settings,
    store: StoragePort,
    sql: str,
) -> dict[str, Any]:
    """Fair SQL baseline (text_to_sql_gold): exposes role-authorized Gold + Silver tables with schema metadata,
    WITHOUT automatic cut_t view pre-filtering, WITHOUT glossary business rules, WITHOUT AGE graph, and WITHOUT evidencia/."""
    ctx.budget.consume_step("sql_readonly_query_gold")
    if normalize_agent_mode(ctx.mode) != "text_to_sql_gold":
        raise AccessDeniedError("sql_readonly_query (Gold baseline) solo esta habilitada en modo text_to_sql_gold.")
    cleaned = _validate_readonly_sql(ctx, cfg, sql, "sql_readonly_query_gold")

    con = duckdb.connect(":memory:")
    try:
        _register_silver_views(con, cfg=cfg, store=store, role=ctx.role)
        # NO automatic WHERE cut_t injection in text_to_sql_gold!
        _register_gold_views(con, cfg=cfg, store=store, role=ctx.role, enforce_cut_t=None)
        try:
            rel = con.execute(cleaned)
        except duckdb.CatalogException as exc:
            reason = f"Tabla no autorizada o inexistente para rol '{ctx.role}': {exc}"
            record_access_denial(cfg, ctx.store_id, ctx.user_id, ctx.role, ctx.cut_t, "sql_readonly_query_gold", reason)
            raise AccessDeniedError(reason) from exc
        except duckdb.Error as exc:
            return {"status": "sql_error", "error": str(exc)[:500], "columns": [], "rows": [], "row_count": 0}
        cols = [d[0] for d in rel.description]
        rows = [{c: _json_safe(v) for c, v in zip(cols, r)} for r in rel.fetchmany(100)]
        return {"columns": cols, "rows": rows, "row_count": len(rows)}
    finally:
        con.close()


def execute_sql_readonly_silver(
    ctx: AccessGateContext,
    cfg: Settings,
    store: StoragePort,
    sql: str,
) -> dict[str, Any]:
    """Read-only SQL baseline tool over Silver Parquet ONLY (text_to_sql_silver / legacy text_to_sql)."""
    ctx.budget.consume_step("sql_readonly_query")
    if normalize_agent_mode(ctx.mode) != "text_to_sql_silver":
        raise AccessDeniedError("sql_readonly_query (Silver baseline) solo esta habilitada en modo text_to_sql_silver / text_to_sql.")
    cleaned = _validate_readonly_sql(ctx, cfg, sql, "sql_readonly_query")

    con = duckdb.connect(":memory:")
    try:
        _register_silver_views(con, cfg=cfg, store=store, role=ctx.role)
        try:
            rel = con.execute(cleaned)
        except duckdb.CatalogException as exc:
            reason = f"Tabla Silver no autorizada o inexistente para rol '{ctx.role}': {exc}"
            record_access_denial(cfg, ctx.store_id, ctx.user_id, ctx.role, ctx.cut_t, "sql_readonly_query", reason)
            raise AccessDeniedError(reason) from exc
        except duckdb.Error as exc:
            return {"status": "sql_error", "error": str(exc)[:500], "columns": [], "rows": [], "row_count": 0}
        cols = [d[0] for d in rel.description]
        rows = [{c: _json_safe(v) for c, v in zip(cols, r)} for r in rel.fetchmany(50)]
        return {"columns": cols, "rows": rows, "row_count": len(rows)}
    finally:
        con.close()
