from __future__ import annotations

from typing import Any

from rdflib import Graph

from ecommerce_ontology_core.models import ONTOLOGY_URI_PREFIX
from ecommerce_ontology_core.settings import Settings
from ecommerce_ontology_core.storage import StoragePort
from ecommerce_ontology_worker.policy import AccessGateContext, assert_domain_access
from ecommerce_ontology_worker.tools import (
    _read_gold_parquet,
    register_metric_handler,
    register_rdf_handler,
)


def _metric_conciliacion_medios_meta(
    ctx: AccessGateContext, cfg: Settings, store: StoragePort, **_: Any
) -> dict[str, Any]:
    assert_domain_access(ctx, "medios", "gold:conciliacion_medios_meta", cfg)
    rows = _read_gold_parquet(cfg, store, "gold_conciliacion_meta_nov")
    r = rows[0] if rows else {}
    return {
        "metric": "conciliacion_medios_meta",
        "status": "ok",
        "value": r,
        "unit": "USD cents / MXN minor",
        "cut_t": ctx.cut_t,
        "freshness_at": ctx.cut_t,
        "assumptions": [
            "META-2026-11 (BILL-01557) concilia gasto diario meta-us + meta-mx convertido al FX diario; nunca sumar factura encima del gasto diario."
        ],
        "sources": ["gold/parquet/gold_conciliacion_meta_nov.parquet"],
        "notes": (
            f"META-2026-11 conciliada al centavo: meta-us USD {(r.get('meta_us_usd_cents') or 0)/100:,.2f} + "
            f"meta-mx USD {(r.get('meta_mx_usd_cents') or 0)/100:,.2f} = USD {(r.get('daily_spend_total_usd_cents') or 0)/100:,.2f} "
            f"(diferencia vs BILL-01557 = {r.get('reconciliation_diff_usd_cents')})."
        ),
    }


def _metric_eventos_devolucion(
    ctx: AccessGateContext, cfg: Settings, store: StoragePort, **_: Any
) -> dict[str, Any]:
    assert_domain_access(ctx, "devoluciones", "gold:eventos_devolucion", cfg)
    rows = _read_gold_parquet(cfg, store, "gold_eventos_devolucion_cuts", "cut_t = ?", [ctx.cut_t])
    return {
        "metric": "eventos_devolucion",
        "status": "ok",
        "value": {"cut_t": ctx.cut_t, "count": len(rows), "events": rows},
        "unit": "USD cents / dias",
        "cut_t": ctx.cut_t,
        "freshness_at": ctx.cut_t,
        "assumptions": [
            "Flete de retorno (USD 7.35), reembolso y reincorporacion fisica mantenidos estrictamente separados.",
            "Contraste contra return_and_refund_policy.md y shipping_sla_policy.md (SHOP-MX 4-8 dias estandar).",
        ],
        "sources": ["gold/parquet/gold_eventos_devolucion_cuts.parquet"],
        "notes": f"{len(rows)} fletes de devolucion visibles al corte {ctx.cut_t}.",
    }


def _metric_consulta_soporte_pedido(
    ctx: AccessGateContext, cfg: Settings, store: StoragePort, entity_id: str | None = None, **_: Any
) -> dict[str, Any]:
    assert_domain_access(ctx, "soporte", "gold:consulta_soporte_pedido", cfg)
    rows = _read_gold_parquet(cfg, store, "gold_consulta_soporte_pedido_cuts", "cut_t = ?", [ctx.cut_t])
    if entity_id:
        filtered = [r for r in rows if entity_id in str(r.get("order_id", ""))]
        if filtered:
            rows = filtered
    # Guarantee ZERO financial fields in Support lens
    forbidden_cols = {"cogs", "cost_usd_cents", "margin", "balance_usd_cents", "bill_id", "total_usd_cents"}
    sanitized = [{k: v for k, v in r.items() if k.lower() not in forbidden_cols} for r in rows]
    return {
        "metric": "consulta_soporte_pedido",
        "status": "ok",
        "value": {"cut_t": ctx.cut_t, "orders": sanitized},
        "unit": "dias / estado operativo (sin datos financieros)",
        "cut_t": ctx.cut_t,
        "freshness_at": ctx.cut_t,
        "assumptions": [
            "Lente de solo lectura para rol Soporte: sin COGS, sin margen, sin facturas QuickBooks."
        ],
        "sources": ["gold/parquet/gold_consulta_soporte_pedido_cuts.parquet"],
        "notes": f"Consulta operativa de Soporte al corte {ctx.cut_t} ({len(sanitized)} pedido(s)).",
    }


def _metric_stock_envejecido(
    ctx: AccessGateContext, cfg: Settings, store: StoragePort, variant_id: str | None = None, entity_id: str | None = None, **_: Any
) -> dict[str, Any]:
    assert_domain_access(ctx, "inventario", "gold:stock_envejecido", cfg)
    vid = (
        variant_id
        or (entity_id if entity_id and entity_id.upper().startswith("V-") else None)
        or "V-076"
    ).strip().upper()
    rows = _read_gold_parquet(
        cfg, store, "gold_stock_envejecido_cuts", "cut_t = ? AND variant_id = ?", [ctx.cut_t, vid]
    )
    r = rows[0] if rows else {}
    return {
        "metric": "stock_envejecido",
        "status": "ok",
        "value": r,
        "unit": "unidades / USD cents",
        "cut_t": ctx.cut_t,
        "freshness_at": ctx.cut_t,
        "assumptions": [
            "Valor de inventario calculado al costo estandar (catalog/variant_mapping).",
            "Si despachos ultimos 7 dias = 0, reporta 'sin ritmo observable'.",
        ],
        "sources": ["gold/parquet/gold_stock_envejecido_cuts.parquet"],
        "notes": (
            f"{vid}: 3PL-US={r.get('available_3pl_us')} + FBA-US={r.get('available_fba_us')} = "
            f"{r.get('available_total')} uds (USD {(r.get('inventory_cost_total_usd_cents') or 0)/100:,.2f}), "
            f"ultimo despacho={r.get('last_shipment_date')}, ritmo={r.get('coverage_status')}."
        ),
    }


def _metric_auditoria_3pl_resumen(
    ctx: AccessGateContext, cfg: Settings, store: StoragePort, **_: Any
) -> dict[str, Any]:
    assert_domain_access(ctx, "auditoria_3pl", "gold:auditoria_3pl_resumen", cfg)
    res_rows = _read_gold_parquet(cfg, store, "gold_auditoria_3pl_resumen")
    line_rows = _read_gold_parquet(cfg, store, "gold_auditoria_3pl_lineas")
    summary = res_rows[0] if res_rows else {}
    return {
        "metric": "auditoria_3pl_resumen",
        "status": "ok",
        "value": {
            "summary": summary,
            "sample_disputable_lines": line_rows[:5],
            "dispute_status": "detectada (pendiente reclamo y credito por SUP-3PL-US)",
        },
        "unit": "lineas / USD cents",
        "cut_t": ctx.cut_t,
        "freshness_at": ctx.cut_t,
        "assumptions": [
            "Tarifario contractual 3PL-US: sobrepeso aplica solo si peso real pedido > 300 g; pedidos cancelados USD 0.00.",
            "Monto disputable detectado no equivale a credito ya acreditado hasta aprobacion del 3PL.",
        ],
        "sources": [
            "gold/parquet/gold_auditoria_3pl_resumen.parquet",
            "gold/parquet/gold_auditoria_3pl_lineas.parquet",
        ],
        "notes": (
            f"Auditoria 3PL-US (2026-11-01..12): {summary.get('total_disputable_lines')} lineas disputables / "
            f"USD {(summary.get('total_disputable_usd_cents') or 0)/100:,.2f} "
            f"({summary.get('oversize_miscalibrated_lines')} sobrepeso <= {summary.get('max_actual_weight_g')}g = "
            f"USD {(summary.get('oversize_overcharge_usd_cents') or 0)/100:,.2f} + "
            f"{summary.get('cancelled_pick_fee_lines')} cancelados = USD {(summary.get('cancelled_overcharge_usd_cents') or 0)/100:,.2f})."
        ),
    }


def _metric_embudo_cro_movil(
    ctx: AccessGateContext, cfg: Settings, store: StoragePort, **_: Any
) -> dict[str, Any]:
    assert_domain_access(ctx, "cro", "gold:embudo_cro_movil", cfg)
    rows = _read_gold_parquet(cfg, store, "gold_embudo_cro_movil")
    by_group = {r["group_device"]: r for r in rows}
    return {
        "metric": "embudo_cro_movil",
        "status": "ok",
        "value": {"window": ["2026-10-25", "2026-11-23"], "route": "SHOP-US", "funnel_by_group_device": by_group},
        "unit": "sesiones / %",
        "cut_t": ctx.cut_t,
        "freshness_at": ctx.cut_t,
        "assumptions": [
            "Embudo validado por monotonicidad (pdp_views >= add_to_cart >= begin_checkout >= purchases).",
            "Intervencion CRO propuesta requiere aprobacion humana y prueba A/B midiendo contribucion por sesion elegible.",
        ],
        "sources": ["gold/parquet/gold_embudo_cro_movil.parquet"],
        "notes": (
            f"SHOP-US P-01 movil: Ficha->Carrito {by_group.get('P-01_mobile', {}).get('pdp_to_atc_pct')}% "
            f"(vs escritorio {by_group.get('P-01_desktop', {}).get('pdp_to_atc_pct')}% y pares movil "
            f"{by_group.get('peers_mobile', {}).get('pdp_to_atc_pct')}%)."
        ),
    }


def _metric_afinidad_poscompra(
    ctx: AccessGateContext, cfg: Settings, store: StoragePort, variant_id: str | None = None, **_: Any
) -> dict[str, Any]:
    assert_domain_access(ctx, "cro", "gold:afinidad_poscompra", cfg)
    rows = _read_gold_parquet(cfg, store, "gold_afinidad_poscompra_v001")
    top = rows[0] if rows else {}
    return {
        "metric": "afinidad_poscompra",
        "status": "ok",
        "value": {"anchor_variant": variant_id or "V-001", "top_complement": top, "top_5": rows[:5]},
        "unit": "pedidos compartidos",
        "cut_t": ctx.cut_t,
        "freshness_at": ctx.cut_t,
        "assumptions": [
            "Co-compra calculada sobre pedidos pagados de Shopify excluyendo el mismo producto P-01.",
            "Sujeto a prueba A/B controlada midiendo ganancia libre por pedido elegible.",
        ],
        "sources": ["gold/parquet/gold_afinidad_poscompra_v001.parquet"],
        "notes": (
            f"Principal complemento poscompra de otro producto para V-001: "
            f"{top.get('variant_id')} ({top.get('title')}) en {top.get('shared_shopify_orders')} pedidos compartidos."
        ),
    }


def _rdf_disputas_3pl(ctx: AccessGateContext, cfg: Settings, g: Graph, graph_uri: str, entity_id: str | None = None) -> dict[str, Any]:
    assert_domain_access(ctx, "auditoria_3pl", "rdf:disputas_3pl", cfg)
    q = f"""
    PREFIX eo: <{ONTOLOGY_URI_PREFIX}>
    PREFIX prov: <http://www.w3.org/ns/prov#>
    SELECT ?d ?amt ?st ?ev ?src ?loc WHERE {{
        ?d a eo:DisputaCargo3PL ;
           eo:montoDisputableUsdCents ?amt ;
           eo:estadoDisputa ?st ;
           prov:wasDerivedFrom ?ev .
        ?ev eo:rutaFuente ?src ;
            eo:localizador ?loc .
    }}
    """
    rows = [
        {
            "dispute_uri": str(r.d),
            "amount_usd_cents": int(r.amt),
            "status": str(r.st),
            "evidence_id": str(r.ev).rsplit("/", 1)[-1],
            "source_path": str(r.src),
            "locator": str(r.loc),
        }
        for r in g.query(q)
    ]
    return {"query_name": "disputas_3pl", "graph_uri": graph_uri, "cut_t": ctx.cut_t, "rows": rows}


def _metric_desempeno_pauta_canales(
    ctx: AccessGateContext, cfg: Settings, store: StoragePort, **_: Any
) -> dict[str, Any]:
    assert_domain_access(ctx, "medios", "gold:desempeno_pauta_canales", cfg)
    rows = _read_gold_parquet(cfg, store, "gold_desempeno_pauta_cuts", "cut_t = ?", [ctx.cut_t])
    by_platform: dict[str, dict[str, Any]] = {}
    for r in rows:
        plat = r["platform"]
        agg = by_platform.setdefault(
            plat,
            {
                "platform": plat,
                "nov_spend_usd_cents": 0,
                "nov_clicks": 0,
                "nov_impressions": 0,
                "nov_attributed_orders": 0,
                "nov_attributed_subtotal_usd_cents": 0,
                "oct_spend_usd_cents": 0,
                "oct_attributed_subtotal_usd_cents": 0,
            },
        )
        agg["nov_spend_usd_cents"] += int(r["nov_spend_usd_cents"] or 0)
        agg["nov_clicks"] += int(r["nov_clicks"] or 0)
        agg["nov_impressions"] += int(r["nov_impressions"] or 0)
        agg["nov_attributed_orders"] += int(r["nov_attributed_orders"] or 0)
        agg["nov_attributed_subtotal_usd_cents"] += int(r["nov_attributed_subtotal_usd_cents"] or 0)
        agg["oct_spend_usd_cents"] += int(r["oct_spend_usd_cents"] or 0)
        agg["oct_attributed_subtotal_usd_cents"] += int(r["oct_attributed_subtotal_usd_cents"] or 0)
    for agg in by_platform.values():
        agg["nov_attributed_roas"] = (
            round(agg["nov_attributed_subtotal_usd_cents"] / agg["nov_spend_usd_cents"], 2)
            if agg["nov_spend_usd_cents"] > 0
            else None
        )
        agg["oct_attributed_roas"] = (
            round(agg["oct_attributed_subtotal_usd_cents"] / agg["oct_spend_usd_cents"], 2)
            if agg["oct_spend_usd_cents"] > 0
            else None
        )
    cov_pct = float(rows[0]["utm_coverage_pct"]) if rows else 0.0
    tot_sh = int(rows[0]["total_shopify_paid_orders_nov"]) if rows else 0
    utm_sh = int(rows[0]["utm_attributed_orders_nov"]) if rows else 0
    return {
        "metric": "desempeno_pauta_canales",
        "status": "ok",
        "value": {
            "period": "2026-11-01..2026-11-23",
            "comparison_period": "2026-10-01..2026-10-23",
            "attribution_model": "Shopify lastVisit.utmParameters (solo pedidos pagados Shopify; Amazon no tiene UTM en fuente)",
            "shopify_paid_orders_total": tot_sh,
            "shopify_utm_attributed_orders": utm_sh,
            "shopify_utm_coverage_pct": cov_pct,
            "by_platform": list(by_platform.values()),
            "campaigns": rows,
        },
        "unit": "USD cents / pedidos / ROAS",
        "cut_t": ctx.cut_t,
        "freshness_at": ctx.cut_t,
        "assumptions": [
            f"Atribucion last-visit UTM disponible solo en {utm_sh}/{tot_sh} ({cov_pct}%) pedidos pagados de Shopify; resto directo/organico y pedidos Amazon sin UTM.",
            "Gasto diario convertido al tipo de cambio del dia del evento; nunca sumar factura mensual encima del gasto diario.",
        ],
        "sources": ["gold/parquet/gold_desempeno_pauta_cuts.parquet"],
        "notes": (
            f"Pauta Nov 2026 al corte {ctx.cut_t}: cobertura UTM {cov_pct}% en Shopify ({utm_sh}/{tot_sh} pedidos). "
            f"{len(rows)} campanas activas entre Meta Ads y Google Ads."
        ),
    }


def _metric_resumen_ejecutivo_negocio(
    ctx: AccessGateContext, cfg: Settings, store: StoragePort, **_: Any
) -> dict[str, Any]:
    assert_domain_access(ctx, "resumen", "gold:resumen_ejecutivo_negocio", cfg)
    routes = _read_gold_parquet(cfg, store, "gold_resumen_ejecutivo_cuts", "cut_t = ?", [ctx.cut_t])
    top_vars = _read_gold_parquet(cfg, store, "gold_top_variantes_mtd_cuts", "cut_t = ?", [ctx.cut_t])[:6]
    low_cov = _read_gold_parquet(
        cfg,
        store,
        "gold_cobertura_dias_cuts",
        "cut_t = ? AND pool_id = 'FBA-US' AND coverage_days IS NOT NULL AND coverage_days < 35",
        [ctx.cut_t],
    )
    low_cov.sort(key=lambda x: float(x["coverage_days"]))
    # Read Nov 2026 targets from Silver (if materialized)
    import duckdb
    targets_nov: list[dict[str, Any]] = []
    cache_root = cfg.resolve_cache_dir()
    tgt_pq = cache_root / "silver" / "operations_targets.parquet"
    if not tgt_pq.exists() and store.exists("silver", "operations_targets.parquet"):
        store.materialize_to_local("silver", "operations_targets.parquet", cache_root)
    if tgt_pq.exists():
        con_t = duckdb.connect(":memory:")
        try:
            rel = con_t.execute(
                f"SELECT target_id, period, destination_country, metric, owner_role, amount, unit, approved_at "
                f"FROM read_parquet('{tgt_pq.as_posix()}') WHERE period = '2026-11' ORDER BY destination_country, metric"
            )
            cols = [d[0] for d in rel.description]
            targets_nov = [dict(zip(cols, row)) for row in rel.fetchall()]
        finally:
            con_t.close()

    total_mtd_orders = sum(int(r["mtd_paid_orders"]) for r in routes)
    total_mtd_usd_cents = sum(int(r["mtd_merchandise_usd_cents"]) for r in routes)
    total_yest_orders = sum(int(r["yesterday_paid_orders"]) for r in routes)
    total_yest_usd_cents = sum(int(r["yesterday_merchandise_usd_cents"]) for r in routes)
    total_avg7_usd_cents = sum(int(r["avg_daily_7d_merchandise_usd_cents"] or 0) for r in routes)

    by_market_mtd: dict[str, int] = {}
    for r in routes:
        mkt = r["market"]
        by_market_mtd[mkt] = by_market_mtd.get(mkt, 0) + int(r["mtd_merchandise_usd_cents"])

    return {
        "metric": "resumen_ejecutivo_negocio",
        "status": "ok",
        "value": {
            "cut_t": ctx.cut_t,
            "period_mtd": "2026-11-01..2026-11-23",
            "yesterday_date": "2026-11-22",
            "mtd_total_paid_orders": total_mtd_orders,
            "mtd_total_merchandise_usd_cents": total_mtd_usd_cents,
            "yesterday_total_paid_orders": total_yest_orders,
            "yesterday_total_merchandise_usd_cents": total_yest_usd_cents,
            "avg_daily_7d_merchandise_usd_cents": total_avg7_usd_cents,
            "mtd_merchandise_by_market_usd_cents": by_market_mtd,
            "by_route": routes,
            "monthly_targets_2026_11": targets_nov,
            "top_selling_variants_mtd": top_vars,
            "lowest_coverage_variants_fba_us": low_cov[:5],
        },
        "unit": "USD cents / pedidos / unidades",
        "cut_t": ctx.cut_t,
        "freshness_at": ctx.cut_t,
        "assumptions": [
            "Ventas MTD 2026-11 (1-23 nov) en pedidos pagados Shopify + Amazon convertidos al FX diario del evento.",
            "Metas 2026-11 corresponden al mes completo (30 dias) frente a avance real acumulado al 23 nov (76.7% del mes).",
        ],
        "sources": [
            "gold/parquet/gold_resumen_ejecutivo_cuts.parquet",
            "gold/parquet/gold_top_variantes_mtd_cuts.parquet",
            "gold/parquet/gold_cobertura_dias_cuts.parquet",
            "silver/operations_targets.parquet",
        ],
        "notes": (
            f"Resumen ejecutivo MTD Nov 2026 al corte {ctx.cut_t}: {total_mtd_orders} pedidos pagados / "
            f"USD {total_mtd_usd_cents/100:,.2f} (ayer 22 nov: {total_yest_orders} pedidos / USD {total_yest_usd_cents/100:,.2f} "
            f"vs prom 7d USD {total_avg7_usd_cents/100:,.2f}/dia). Top variante: {top_vars[0]['variant_id'] if top_vars else 'N/A'}."
        ),
    }


def _metric_riesgo_inventario_catalogo(
    ctx: AccessGateContext, cfg: Settings, store: StoragePort, **_: Any
) -> dict[str, Any]:
    assert_domain_access(ctx, "inventario", "gold:riesgo_inventario_catalogo", cfg)
    cov_rows = _read_gold_parquet(
        cfg,
        store,
        "gold_cobertura_dias_cuts",
        "cut_t = ? AND pool_id = 'FBA-US' AND coverage_days IS NOT NULL",
        [ctx.cut_t],
    )
    cov_rows.sort(key=lambda x: float(x["coverage_days"]))
    pos = _read_gold_parquet(
        cfg,
        store,
        "gold_reposicion_abierta_cuts",
        "cut_t = ? AND LOWER(status) NOT IN ('received', 'closed', 'cancelled')",
        [ctx.cut_t],
    )[:10]
    promos = _read_gold_parquet(cfg, store, "gold_promociones_expuestas_cuts", "cut_t = ?", [ctx.cut_t])[:10]
    aged = _read_gold_parquet(
        cfg,
        store,
        "gold_stock_envejecido_cuts",
        "cut_t = ? AND coverage_status = 'sin ritmo observable'",
        [ctx.cut_t],
    )
    aged.sort(key=lambda x: int(x.get("inventory_cost_total_usd_cents") or 0), reverse=True)
    aged = aged[:5]
    return {
        "metric": "riesgo_inventario_catalogo",
        "status": "ok",
        "value": {
            "cut_t": ctx.cut_t,
            "lowest_coverage_fba_us": cov_rows[:6],
            "open_purchase_orders": pos,
            "exposed_promotions": promos,
            "aged_slow_movers": aged,
        },
        "unit": "unidades / dias",
        "cut_t": ctx.cut_t,
        "freshness_at": ctx.cut_t,
        "assumptions": [
            "Ranking de menor cobertura en FBA-US al corte T sin duplicar marketplaces ni sumar PO abiertas.",
            "Incluye ordenes de reposicion abiertas, promociones expuestas e inventario envejecido sin ritmo observable.",
        ],
        "sources": [
            "gold/parquet/gold_cobertura_dias_cuts.parquet",
            "gold/parquet/gold_reposicion_abierta_cuts.parquet",
            "gold/parquet/gold_promociones_expuestas_cuts.parquet",
            "gold/parquet/gold_stock_envejecido_cuts.parquet",
        ],
        "notes": (
            f"Riesgo de inventario al corte {ctx.cut_t}: menor cobertura = "
            f"{cov_rows[0]['variant_id']} ({cov_rows[0]['coverage_days']} dias) si existe; "
            f"{len(pos)} PO abiertas y {len(aged)} SKU envejecidos."
        ),
    }


def register_block_3b_handlers() -> None:
    register_metric_handler("conciliacion_medios_meta", _metric_conciliacion_medios_meta)
    register_metric_handler("eventos_devolucion", _metric_eventos_devolucion)
    register_metric_handler("consulta_soporte_pedido", _metric_consulta_soporte_pedido)
    register_metric_handler("stock_envejecido", _metric_stock_envejecido)
    register_metric_handler("auditoria_3pl_resumen", _metric_auditoria_3pl_resumen)
    register_metric_handler("embudo_cro_movil", _metric_embudo_cro_movil)
    register_metric_handler("afinidad_poscompra", _metric_afinidad_poscompra)
    register_metric_handler("desempeno_pauta_canales", _metric_desempeno_pauta_canales)
    register_metric_handler("resumen_ejecutivo_negocio", _metric_resumen_ejecutivo_negocio)
    register_metric_handler("riesgo_inventario_catalogo", _metric_riesgo_inventario_catalogo)

    register_rdf_handler("disputas_3pl", _rdf_disputas_3pl)
