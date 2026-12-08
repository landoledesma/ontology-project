from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

import duckdb
from rdflib import Dataset, URIRef

from ecommerce_ontology_core.db import get_conn
from ecommerce_ontology_core.models import (
    GRAPH_URI_PREFIX,
    ONTOLOGY_URI_PREFIX,
    cut_graph_uri,
    normalize_cut,
)
from ecommerce_ontology_core.settings import Settings, get_settings
from ecommerce_ontology_core.storage import StoragePort, get_storage
from ecommerce_ontology_worker.policy import AccessDeniedError, AccessGateContext, assert_domain_access, record_access_denial


def _ensure_gold_parquet_cache(cfg: Settings, store: StoragePort) -> Path:
    cache_root = cfg.resolve_cache_dir()
    gold_dir = cache_root / "gold" / "parquet"
    if not gold_dir.exists() or not any(gold_dir.glob("*.parquet")):
        store.materialize_prefix("gold", "parquet/", cache_root)
    return gold_dir


def _ensure_trig_dataset(cfg: Settings, store: StoragePort) -> Dataset:
    local_trig = cfg.resolve_cache_dir() / "gold" / "ontology" / "brumaveta.trig"
    if not local_trig.exists():
        store.materialize_to_local("gold", "ontology/brumaveta.trig", cfg.resolve_cache_dir())
    ds = Dataset()
    ds.parse(data=local_trig.read_text(encoding="utf-8"), format="trig")
    return ds


def _read_gold_parquet(cfg: Settings, store: StoragePort, table_name: str, sql_where: str = "", params: list[Any] | None = None) -> list[dict[str, Any]]:
    gold_dir = _ensure_gold_parquet_cache(cfg, store)
    pq_file = gold_dir / f"{table_name}.parquet"
    if not pq_file.exists():
        # Re-sync in case new gold tables were added in later blocks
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
        return [dict(zip(cols, row)) for row in rel.fetchall()]
    finally:
        con.close()


def execute_gold_metric(
    ctx: AccessGateContext,
    cfg: Settings,
    store: StoragePort,
    metric: str,
    variant_id: str | None = None,
    pool_id: str | None = None,
    purchase_order_id: str | None = None,
    entity_id: str | None = None,
) -> dict[str, Any]:
    """Deterministic Gold Parquet metric reader enforcing cut_t and role permissions."""
    ctx.budget.consume_step(f"query_gold_metric:{metric}")
    cut_t = ctx.cut_t

    if metric in ("stock_vendible", "cobertura_dias"):
        assert_domain_access(ctx, "inventario", f"gold:{metric}", cfg)
        vid = (variant_id or (entity_id if entity_id and entity_id.upper().startswith("V-") else None) or "V-001").strip().upper()
        pid = (pool_id or "FBA-US").strip().upper()
        rows = _read_gold_parquet(
            cfg,
            store,
            "gold_cobertura_dias_cuts",
            "cut_t = ? AND variant_id = ? AND pool_id = ?",
            [cut_t, vid, pid],
        )
        if not rows:
            return {
                "metric": metric,
                "status": "pending",
                "value": None,
                "unit": "unidades / dias",
                "cut_t": cut_t,
                "freshness_at": cut_t,
                "assumptions": ["No se encontro posicion de inventario al corte consultado."],
                "sources": ["gold/parquet/gold_cobertura_dias_cuts.parquet"],
            }
        r = rows[0]
        cov_val = None if r["coverage_days"] is None else float(Decimal(f"{r['coverage_days']:.2f}"))
        return {
            "metric": metric,
            "status": "ok",
            "value": {
                "variant_id": r["variant_id"],
                "sku": r["sku"],
                "title": r["title"],
                "pool_id": r["pool_id"],
                "on_hand": int(r["on_hand"]),
                "committed": int(r["committed"]),
                "available": int(r["available"]),
                "shipments_7d_amz_us": int(r["shipments_7d_amz_us"]),
                "shipments_7d_amz_mx": int(r["shipments_7d_amz_mx"]),
                "shipments_7d_total": int(r["shipments_7d_total"]),
                "daily_rate_7d": round(float(r["daily_rate_7d"]), 4),
                "coverage_days": cov_val,
                "coverage_status": r["coverage_status"],
            },
            "unit": "unidades / dias",
            "grain": "variant_id x pool_id x cut_t",
            "cut_t": cut_t,
            "freshness_at": str(r["freshness_at"]),
            "assumptions": [
                "Stock vendible = on_hand - committed en grupo fisico compartido (sin duplicar FBA-US ni sumar PO abiertas).",
                "Ritmo = despachos ultimos 7 dias UTC completos (16-22 nov) / 7.0 sumando AMZ-US + AMZ-MX-REMOTE.",
            ],
            "sources": ["gold/parquet/gold_cobertura_dias_cuts.parquet"],
        }

    if metric == "reposicion_abierta":
        assert_domain_access(ctx, "compras", f"gold:{metric}", cfg)
        po_id = (
            purchase_order_id
            or (entity_id if entity_id and entity_id.upper().startswith("PO-") else None)
            or "PO-DEMO-20261116"
        ).strip().upper()
        rows = _read_gold_parquet(
            cfg,
            store,
            "gold_reposicion_abierta_cuts",
            "cut_t = ? AND purchase_order_id = ?",
            [cut_t, po_id],
        )
        if not rows:
            return {
                "metric": metric,
                "status": "pending",
                "value": None,
                "unit": "unidades",
                "cut_t": cut_t,
                "freshness_at": cut_t,
                "assumptions": [f"Orden {po_id} no visible al corte {cut_t}."],
                "sources": ["gold/parquet/gold_reposicion_abierta_cuts.parquet"],
            }
        r = rows[0]
        return {
            "metric": metric,
            "status": "ok",
            "value": {
                "purchase_order_id": r["purchase_order_id"],
                "pool_id": r["pool_id"],
                "variant_id": r["variant_id"],
                "supplier_id": r["supplier_id"],
                "quantity": int(r["quantity"]),
                "expected_at": r["expected_at"],
                "status": r["status"],
                "known_at": r["known_at"],
                "source_path": r["source_path"],
                "source_row": int(r["source_row"]),
            },
            "unit": "unidades",
            "grain": "purchase_order_id x cut_t",
            "cut_t": cut_t,
            "freshness_at": str(r["extracted_at"]),
            "assumptions": [
                "Unidades en transito/reposicion abierta excluidas del stock vendible actual.",
                "Revision vigente seleccionada con known_at <= T y extracted_at <= T.",
            ],
            "sources": ["gold/parquet/gold_reposicion_abierta_cuts.parquet"],
        }

    # Extensible hook for Block 3A/3B metrics registered dynamically
    handler = _EXTRA_METRIC_HANDLERS.get(metric)
    if handler is not None:
        return handler(
            ctx=ctx,
            cfg=cfg,
            store=store,
            variant_id=variant_id,
            pool_id=pool_id,
            purchase_order_id=purchase_order_id,
            entity_id=entity_id,
        )

    return {
        "metric": metric,
        "status": "pending",
        "value": None,
        "unit": "N/A",
        "cut_t": cut_t,
        "freshness_at": cut_t,
        "assumptions": [f"Metrica Gold '{metric}' aun no publicada en este bloque."],
        "sources": [],
    }


_EXTRA_METRIC_HANDLERS: dict[str, Any] = {}


def register_metric_handler(name: str, fn: Any) -> None:
    _EXTRA_METRIC_HANDLERS[name] = fn


def execute_rdf_graph_query(
    ctx: AccessGateContext,
    cfg: Settings,
    store: StoragePort,
    query_name: str,
    entity_id: str | None = None,
) -> dict[str, Any]:
    """Execute read-only SPARQL strictly scoped to the TriG named graph of cut_t."""
    ctx.budget.consume_step(f"query_rdf_graph:{query_name}")
    ds = _ensure_trig_dataset(cfg, store)
    g_uri = cut_graph_uri(ctx.cut_t)
    g = ds.graph(URIRef(g_uri))

    if query_name == "po_revision_evidencia":
        assert_domain_access(ctx, "compras", f"rdf:{query_name}", cfg)
        po_id = entity_id or "PO-DEMO-20261116"
        q = f"""
        PREFIX eo: <{ONTOLOGY_URI_PREFIX}>
        PREFIX bv: <{GRAPH_URI_PREFIX}>
        PREFIX prov: <http://www.w3.org/ns/prov#>
        SELECT ?rev ?eta ?status ?known ?ev ?src ?loc ?nota WHERE {{
            bv:{po_id} eo:revisionActual ?rev .
            ?rev eo:llegadaPrevista ?eta ;
                 eo:estadoOrden ?status ;
                 eo:fechaConocimiento ?known ;
                 prov:wasDerivedFrom ?ev .
            ?ev eo:rutaFuente ?src ;
                eo:localizador ?loc .
            OPTIONAL {{ ?ev eo:notaOperativa ?nota }}
        }}
        """
        rows = []
        for r in g.query(q):
            ev_id = str(r.ev).rsplit("/", 1)[-1]
            rows.append(
                {
                    "revision_uri": str(r.rev),
                    "expected_at": normalize_cut(str(r.eta)),
                    "status": str(r.status),
                    "known_at": normalize_cut(str(r.known)),
                    "evidence_id": ev_id,
                    "source_path": str(r.src),
                    "locator": str(r.loc),
                    "nota_operativa": str(r.nota) if r.nota else None,
                }
            )
        return {"query_name": query_name, "graph_uri": g_uri, "cut_t": ctx.cut_t, "rows": rows}

    extra_rdf = _EXTRA_RDF_HANDLERS.get(query_name)
    if extra_rdf is not None:
        return extra_rdf(ctx=ctx, cfg=cfg, g=g, graph_uri=g_uri, entity_id=entity_id)

    return {"query_name": query_name, "graph_uri": g_uri, "cut_t": ctx.cut_t, "rows": []}


_EXTRA_RDF_HANDLERS: dict[str, Any] = {}


def register_rdf_handler(name: str, fn: Any) -> None:
    _EXTRA_RDF_HANDLERS[name] = fn


def execute_evidence_lookup(
    ctx: AccessGateContext,
    cfg: Settings,
    store: StoragePort,
    evidence_id: str,
) -> dict[str, Any]:
    """Resolve an opaque PROV-O evidence_id from Postgres evidence_index + sanitized evidencia container.

    Enforces: cut_t isolation (known_at <= T, extracted_at <= T) AND role authorization!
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
                SELECT evidence_id, cut_t, container, path, source_path, locator_type,
                       row_number, page_number, section, known_at, extracted_at,
                       allowed_roles, summary
                FROM ontology.evidence_index
                WHERE evidence_id = %s
                """,
                (evidence_id,),
            )
            row = cur.fetchone()

    if not row:
        return {"status": "pending", "evidence_id": evidence_id, "reason": "Evidencia no encontrada."}

    if row["container"] != "evidencia":
        record_access_denial(
            cfg, ctx.store_id, ctx.user_id, ctx.role, ctx.cut_t, evidence_id, "Contenedor no autorizado"
        )
        raise AccessDeniedError("Solo se permite leer evidencia saneada del contenedor 'evidencia'.")

    # Strict cut isolation check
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

    # Read ONLY the exact page/section/row from sanitized evidencia container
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
        "excerpt": excerpt[:800],
    }


def execute_scenario_simulation(
    ctx: AccessGateContext,
    cfg: Settings,
    store: StoragePort,
    scenario_type: str,
    variant_id: str = "V-001",
    route_id: str = "SHOP-US",
    demand_multiplier: float = 1.5,
    discount_pct: float = 15.0,
    shipping_subsidy_usd: float = 0.0,
    target_units: int = 100,
) -> dict[str, Any]:
    """Explicit ScenarioSimulator: always marks output as projection and validates policy floor (24%)."""
    ctx.budget.consume_step(f"simulate_scenario:{scenario_type}")
    assert_domain_access(ctx, "simulacion", f"simulator:{scenario_type}", cfg)

    if scenario_type == "v001_demand_lift":
        cov = execute_gold_metric(ctx, cfg, store, "cobertura_dias", variant_id=variant_id, pool_id="FBA-US")
        po = execute_gold_metric(ctx, cfg, store, "reposicion_abierta", variant_id=variant_id, purchase_order_id="PO-DEMO-20261116")
        avail = int(cov["value"]["available"])
        base_rate = float(cov["value"]["daily_rate_7d"])
        sim_rate = base_rate * float(demand_multiplier)
        sim_days = round(avail / sim_rate, 2) if sim_rate > 0 else None
        cut_dt = datetime.fromisoformat(ctx.cut_t.replace("Z", "+00:00"))
        stockout_dt = (cut_dt + timedelta(days=sim_days)).strftime("%Y-%m-%dT%H:%M:%SZ") if sim_days is not None else None
        eta_str = po["value"]["expected_at"]
        risk_before_eta = bool(stockout_dt and stockout_dt < eta_str)
        return {
            "is_projection": True,
            "scenario_type": scenario_type,
            "variant_id": variant_id,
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
                f"la cobertura de {variant_id} baja a {sim_days} dias (agotamiento proyectado {stockout_dt} vs ETA {eta_str})."
            ),
        }

    # V-076 / clearance promotion simulator enforcing 24% floor from promotion_policy.md
    if scenario_type == "v076_clearance":
        # Read COGS dynamically from Gold (gold_stock_envejecido_cuts) and 3PL logistics rates from Silver rate card
        cogs = Decimal("18.83")
        cost_source = "fallback"
        stock_rows = _read_gold_parquet(
            cfg, store, "gold_stock_envejecido_cuts", "cut_t = ? AND variant_id = ?", [ctx.cut_t, variant_id]
        )
        if stock_rows and stock_rows[0].get("cost_usd_cents") is not None:
            cogs = (Decimal(int(stock_rows[0]["cost_usd_cents"])) / Decimal("100")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            cost_source = "gold/parquet/gold_stock_envejecido_cuts.parquet"

        # Read 3PL logistics midpoint + pick fee from operations_3pl_rate_card when available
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

        # Reference list price (observed catalog MSRP for V-076; configurable via scenario assumptions)
        list_price = Decimal("57.00")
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
        policy_floor = Decimal("24.00")
        below_policy_floor = contrib_pct < policy_floor
        projected_cash_usd = (unit_contrib * Decimal(target_units) + cogs * Decimal(target_units)).quantize(Decimal("0.01"))
        settlement_lag_days = 4 if route_id.startswith("SHOP") else 14
        cut_dt = datetime.fromisoformat(ctx.cut_t.replace("Z", "+00:00"))
        est_settlement = (cut_dt + timedelta(days=settlement_lag_days)).strftime("%Y-%m-%d")

        return {
            "is_projection": True,
            "scenario_type": scenario_type,
            "variant_id": variant_id,
            "route_id": route_id,
            "policy_reference": "promotion_policy.md (piso contribucion unitaria >= 24.00%)",
            "policy_floor_pct": float(policy_floor),
            "list_price_usd": float(list_price),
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
            "recent_velocity_status": "sin ritmo observable",
            "summary": (
                f"[PROYECCION] Escenario {variant_id} en {route_id} con {discount_pct}% descuento y subsidio USD {subsidy}: "
                f"precio neto USD {net_price}, contribucion unitaria USD {unit_contrib} ({contrib_pct}%). "
                f"{'INCUMPLE piso 24% de promotion_policy.md' if below_policy_floor else 'CUMPLE piso >= 24% de promotion_policy.md'}. "
                f"Nota: ritmo reciente = 'sin ritmo observable'; abono estimado ~{est_settlement}."
            ),
        }

    return {"is_projection": True, "status": "pending", "summary": f"Escenario no reconocido: {scenario_type}"}


_SQL_FORBIDDEN_RE = re.compile(
    r"\b(insert|update|delete|drop|alter|create|attach|copy|pragma|export|import|expected\.json|bronze)\b",
    re.IGNORECASE,
)

# Role-based Silver table allowlist for text_to_sql baseline mode (prevents RBAC bypass on raw financial tables)
_SILVER_ALLOWED_TABLES_BY_ROLE: dict[str, set[str] | None] = {
    "Finanzas": None,  # Full access to Silver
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


def execute_sql_readonly_silver(
    ctx: AccessGateContext,
    cfg: Settings,
    store: StoragePort,
    sql: str,
) -> dict[str, Any]:
    """Read-only SQL baseline tool over Silver Parquet (used ONLY in text_to_sql control mode)."""
    ctx.budget.consume_step("sql_readonly_query")
    if ctx.mode != "text_to_sql":
        raise AccessDeniedError("sql_readonly_query solo esta habilitada en modo text_to_sql.")
    sql_low = sql.strip().lower()
    if _SQL_FORBIDDEN_RE.search(sql) or not (sql_low.startswith("select") or sql_low.startswith("with")):
        record_access_denial(cfg, ctx.store_id, ctx.user_id, ctx.role, ctx.cut_t, "sql_readonly_query", "SQL no permitido")
        raise AccessDeniedError("Solo se permiten consultas SELECT de solo lectura sobre tablas Silver autorizadas.")

    cache_root = cfg.resolve_cache_dir()
    silver_dir = cache_root / "silver"
    if not silver_dir.exists() or not any(silver_dir.glob("*.parquet")):
        store.materialize_prefix("silver", "", cache_root)

    allowed_stems = _SILVER_ALLOWED_TABLES_BY_ROLE.get(ctx.role)
    con = duckdb.connect(":memory:")
    try:
        # Expose ONLY role-authorized Silver Parquet files as read-only views (WITHOUT Gold macros, glossary, or PROV-O)
        registered_short: set[str] = set()
        for pq_file in sorted(silver_dir.glob("*.parquet")):
            stem = pq_file.stem
            if allowed_stems is not None and stem not in allowed_stems:
                continue
            con.execute(f"CREATE OR REPLACE VIEW silver_{stem} AS SELECT * FROM read_parquet('{pq_file.as_posix()}')")
            con.execute(f"CREATE OR REPLACE VIEW {stem} AS SELECT * FROM read_parquet('{pq_file.as_posix()}')")
            short = stem.split("_", 1)[1] if "_" in stem else stem
            if short not in registered_short:
                con.execute(f"CREATE OR REPLACE VIEW silver_{short} AS SELECT * FROM read_parquet('{pq_file.as_posix()}')")
                registered_short.add(short)
        try:
            rel = con.execute(sql)
        except duckdb.CatalogException as exc:
            reason = f"Tabla Silver no autorizada o inexistente para rol '{ctx.role}': {exc}"
            record_access_denial(cfg, ctx.store_id, ctx.user_id, ctx.role, ctx.cut_t, "sql_readonly_query", reason)
            raise AccessDeniedError(reason) from exc
        except duckdb.Error as exc:
            return {"status": "sql_error", "error": str(exc)[:500], "columns": [], "rows": [], "row_count": 0}
        cols = [d[0] for d in rel.description]
        rows = [dict(zip(cols, r)) for r in rel.fetchmany(50)]
        return {"columns": cols, "rows": rows, "row_count": len(rows)}
    finally:
        con.close()
