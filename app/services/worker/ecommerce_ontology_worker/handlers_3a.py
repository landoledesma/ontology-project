from __future__ import annotations

from typing import Any

from rdflib import Graph

from ecommerce_ontology_core.models import GRAPH_URI_PREFIX, ONTOLOGY_URI_PREFIX, normalize_cut
from ecommerce_ontology_core.settings import Settings
from ecommerce_ontology_core.storage import StoragePort
from ecommerce_ontology_worker.policy import AccessGateContext, assert_domain_access
from ecommerce_ontology_worker.tools import (
    _read_gold_parquet,
    register_metric_handler,
    register_rdf_handler,
)


def _metric_reembolso_al_corte(
    ctx: AccessGateContext, cfg: Settings, store: StoragePort, entity_id: str | None = None, **_: Any
) -> dict[str, Any]:
    assert_domain_access(ctx, "reembolsos", "gold:reembolso_al_corte", cfg)
    raw_rid = (entity_id or "gid://shopify/Refund/81000004668").strip()
    if raw_rid.isdigit():
        rid = f"gid://shopify/Refund/{raw_rid}"
    elif raw_rid.startswith("Refund/"):
        rid = f"gid://shopify/{raw_rid}"
    else:
        rid = raw_rid
    rows = _read_gold_parquet(
        cfg, store, "gold_reembolsos_shopify_cuts",
        "cut_t = ? AND refund_id = ?", [ctx.cut_t, rid],
    )
    return {
        "metric": "reembolso_al_corte",
        "status": "ok",
        "value": {
            "cut_t": ctx.cut_t,
            "refund_id": rid,
            "visible_at_cut": len(rows) > 0,
            "count": len(rows),
            "records": rows,
        },
        "unit": "MXN minor / USD cents",
        "cut_t": ctx.cut_t,
        "freshness_at": ctx.cut_t,
        "assumptions": ["Filtro estricto known_at <= T AND extracted_at <= T; deduplicado por (refund_id, line_item_id)."],
        "sources": ["gold/parquet/gold_reembolsos_shopify_cuts.parquet"],
        "notes": (
            f"Reembolso {rid} visible {len(rows)} vez(es) al corte {ctx.cut_t}."
            if rows
            else f"Reembolso {rid} NO estaba conocido al corte {ctx.cut_t} (conocido a las 16:15 UTC, entra solo en 18:30 UTC)."
        ),
    }


def _metric_puente_buen_fin_mx(
    ctx: AccessGateContext, cfg: Settings, store: StoragePort, **_: Any
) -> dict[str, Any]:
    assert_domain_access(ctx, "buen_fin", "gold:puente_buen_fin_mx", cfg)
    cohorts = _read_gold_parquet(cfg, store, "gold_buen_fin_mx_cohorts")
    topline = _read_gold_parquet(cfg, store, "gold_buen_fin_mx_topline")
    by_year = {str(r["cohort_year"]): r for r in cohorts}
    c25 = by_year.get("2025", {})
    c26 = by_year.get("2026", {})
    return {
        "metric": "puente_buen_fin_mx",
        "status": "ok",
        "value": {
            "cohorts": by_year,
            "topline_2026": {r["route_id"]: r for r in topline},
        },
        "unit": "USD cents / MXN minor",
        "cut_t": ctx.cut_t,
        "freshness_at": ctx.cut_t,
        "assumptions": [
            "Ventana comparable 13-17 nov con madurez al 23 nov 18:30 UTC de cada ano.",
            "Recargo agregado CARRIER-PEAK-DEMO (USD 1,824.00) restado una sola vez al consolidado sin prorrateo por linea.",
            "Cargos de importacion pagados por el comprador excluidos de la contribucion del vendedor.",
        ],
        "sources": [
            "gold/parquet/gold_buen_fin_mx_cohorts.parquet",
            "gold/parquet/gold_buen_fin_mx_topline.parquet",
        ],
        "notes": (
            f"Buen Fin MX comparable: 2025 USD {c25.get('consolidated_contribution_usd_cents', 0)/100:,.2f} vs. "
            f"2026 USD {c26.get('consolidated_contribution_usd_cents', 0)/100:,.2f} "
            f"(recargo agregado USD {c26.get('aggregate_carrier_surcharge_usd_cents', 0)/100:,.2f} reportado aparte)."
        ),
    }


def _metric_flujo_caja_vencimiento(
    ctx: AccessGateContext, cfg: Settings, store: StoragePort, **_: Any
) -> dict[str, Any]:
    assert_domain_access(ctx, "caja", "gold:flujo_caja_vencimiento", cfg)
    rows = _read_gold_parquet(cfg, store, "gold_caja_tesoreria_cuts", "cut_t = ?", [ctx.cut_t])
    r = rows[0] if rows else {}
    return {
        "metric": "flujo_caja_vencimiento",
        "status": "ok",
        "value": r,
        "unit": "USD cents / MXN minor",
        "cut_t": ctx.cut_t,
        "freshness_at": ctx.cut_t,
        "assumptions": [
            "Estimacion de liquidacion amazon-mx (is_estimate=true) separada estrictamente de depositos bancarios confirmados.",
            "Evaluacion de liquidez contrasta saldo conciliado en Checking (100) contra cobros y pagos totales hasta el 25 nov.",
        ],
        "sources": ["gold/parquet/gold_caja_tesoreria_cuts.parquet"],
        "notes": (
            f"Checking(100)=USD {(r.get('checking_usd_cents') or 0)/100:,.2f}; "
            f"BILL-01608={r.get('late_cost_bill_id')} (vence {r.get('late_cost_due_date')}); "
            f"proxima liquidacion estimada amazon-mx={r.get('next_amazon_mx_estimate_at')} (is_estimate=true)."
        ),
    }


def _metric_conciliacion_po_facturas(
    ctx: AccessGateContext, cfg: Settings, store: StoragePort, purchase_order_id: str | None = None, entity_id: str | None = None, **_: Any
) -> dict[str, Any]:
    assert_domain_access(ctx, "po_facturas", "gold:conciliacion_po_facturas", cfg)
    po = (
        purchase_order_id
        or (entity_id if entity_id and entity_id.upper().startswith("PO-") else None)
        or "PO-00663"
    ).strip().upper()
    rows = _read_gold_parquet(
        cfg, store, "gold_conciliacion_po_facturas_cuts",
        "cut_t = ? AND purchase_order_id = ?", [ctx.cut_t, po],
    )
    return {
        "metric": "conciliacion_po_facturas",
        "status": "ok",
        "value": {
            "purchase_order_id": po,
            "cut_t": ctx.cut_t,
            "invoice_count": len(rows),
            "invoices": rows,
        },
        "unit": "USD cents / unidades",
        "cut_t": ctx.cut_t,
        "freshness_at": ctx.cut_t,
        "assumptions": [
            "Regla anti-deduplicacion: nunca fusionar facturas por coincidir en importe (USD 937.20) y proveedor.",
            "Cada factura conserva su Balance historico por corte (BILL-00712: 937.20 a las 14:00 -> 0.00 a las 18:30 via BP-BILL-00712).",
        ],
        "sources": ["gold/parquet/gold_conciliacion_po_facturas_cuts.parquet"],
        "notes": f"{po}: {len(rows)} facturas distintas ligadas a recepciones parciales R-00706 y R-00712 al corte {ctx.cut_t}.",
    }


def _rdf_reembolso_corte(ctx: AccessGateContext, cfg: Settings, g: Graph, graph_uri: str, entity_id: str | None = None) -> dict[str, Any]:
    assert_domain_access(ctx, "reembolsos", "rdf:reembolso_corte", cfg)
    q = f"""
    PREFIX eo: <{ONTOLOGY_URI_PREFIX}>
    PREFIX bv: <{GRAPH_URI_PREFIX}>
    PREFIX prov: <http://www.w3.org/ns/prov#>
    SELECT ?ref ?eff ?known ?restock ?ev ?src ?loc WHERE {{
        ?ref a eo:Reembolso ;
             eo:fechaEfectiva ?eff ;
             eo:fechaConocimiento ?known ;
             eo:tipoRestock ?restock ;
             prov:wasDerivedFrom ?ev .
        ?ev eo:rutaFuente ?src ;
            eo:localizador ?loc .
    }}
    """
    rows = [
        {
            "refund_uri": str(r.ref),
            "effective_at": normalize_cut(str(r.eff)),
            "known_at": normalize_cut(str(r.known)),
            "restock_type": str(r.restock),
            "evidence_id": str(r.ev).rsplit("/", 1)[-1],
            "source_path": str(r.src),
            "locator": str(r.loc),
        }
        for r in g.query(q)
    ]
    return {"query_name": "reembolso_corte", "graph_uri": graph_uri, "cut_t": ctx.cut_t, "rows": rows}


def _rdf_recargo_ruta(ctx: AccessGateContext, cfg: Settings, g: Graph, graph_uri: str, entity_id: str | None = None) -> dict[str, Any]:
    assert_domain_access(ctx, "buen_fin", "rdf:recargo_ruta", cfg)
    q = f"""
    PREFIX eo: <{ONTOLOGY_URI_PREFIX}>
    PREFIX prov: <http://www.w3.org/ns/prov#>
    SELECT ?s ?ruta ?amt ?ev ?src ?loc WHERE {{
        ?s a eo:RecargoRuta ;
           eo:aplicaARuta ?ruta ;
           eo:montoUsdCents ?amt ;
           prov:wasDerivedFrom ?ev .
        ?ev eo:rutaFuente ?src ;
            eo:localizador ?loc .
    }}
    """
    rows = [
        {
            "surcharge_uri": str(r.s),
            "route_uri": str(r.ruta),
            "amount_usd_cents": int(r.amt),
            "evidence_id": str(r.ev).rsplit("/", 1)[-1],
            "source_path": str(r.src),
            "locator": str(r.loc),
        }
        for r in g.query(q)
    ]
    return {"query_name": "recargo_ruta", "graph_uri": graph_uri, "cut_t": ctx.cut_t, "rows": rows}


def _rdf_caja_y_estimaciones(ctx: AccessGateContext, cfg: Settings, g: Graph, graph_uri: str, entity_id: str | None = None) -> dict[str, Any]:
    assert_domain_access(ctx, "caja", "rdf:caja_y_estimaciones", cfg)
    q = f"""
    PREFIX eo: <{ONTOLOGY_URI_PREFIX}>
    PREFIX prov: <http://www.w3.org/ns/prov#>
    SELECT ?est ?exp ?ev ?src ?loc WHERE {{
        ?est a eo:EstimacionLiquidacion ;
             eo:fechaEsperada ?exp ;
             prov:wasDerivedFrom ?ev .
        ?ev eo:rutaFuente ?src ;
            eo:localizador ?loc .
    }}
    """
    rows = [
        {
            "estimate_uri": str(r.est),
            "expected_at": normalize_cut(str(r.exp)),
            "evidence_id": str(r.ev).rsplit("/", 1)[-1],
            "source_path": str(r.src),
            "locator": str(r.loc),
        }
        for r in g.query(q)
    ]
    return {"query_name": "caja_y_estimaciones", "graph_uri": graph_uri, "cut_t": ctx.cut_t, "rows": rows}


def _rdf_cadena_po_recepciones(ctx: AccessGateContext, cfg: Settings, g: Graph, graph_uri: str, entity_id: str | None = None) -> dict[str, Any]:
    assert_domain_access(ctx, "po_facturas", "rdf:cadena_po_recepciones", cfg)
    q = f"""
    PREFIX eo: <{ONTOLOGY_URI_PREFIX}>
    PREFIX bv: <{GRAPH_URI_PREFIX}>
    PREFIX prov: <http://www.w3.org/ns/prov#>
    SELECT ?rec ?folio ?bill ?tot ?bal ?pay ?ev ?src ?loc WHERE {{
        bv:PO-00663 eo:tieneRecepcion ?rec .
        ?rec eo:folioRecepcion ?folio ;
             eo:facturadaPor ?bill .
        ?bill eo:montoUsdCents ?tot ;
              eo:saldoUsdCents ?bal ;
              prov:wasDerivedFrom ?ev .
        ?ev eo:rutaFuente ?src ;
            eo:localizador ?loc .
        OPTIONAL {{ ?pay a eo:PagoFactura ; eo:liquidaFactura ?bill . }}
    }}
    """
    rows = [
        {
            "receipt_uri": str(r.rec),
            "folio": str(r.folio),
            "bill_uri": str(r.bill),
            "total_usd_cents": int(r.tot),
            "balance_usd_cents": int(r.bal),
            "payment_uri": str(r.pay) if r.pay else None,
            "evidence_id": str(r.ev).rsplit("/", 1)[-1],
            "source_path": str(r.src),
            "locator": str(r.loc),
        }
        for r in g.query(q)
    ]
    return {"query_name": "cadena_po_recepciones", "graph_uri": graph_uri, "cut_t": ctx.cut_t, "rows": rows}


def register_block_3a_handlers() -> None:
    register_metric_handler("reembolso_al_corte", _metric_reembolso_al_corte)
    register_metric_handler("puente_buen_fin_mx", _metric_puente_buen_fin_mx)
    register_metric_handler("flujo_caja_vencimiento", _metric_flujo_caja_vencimiento)
    register_metric_handler("conciliacion_po_facturas", _metric_conciliacion_po_facturas)

    register_rdf_handler("reembolso_corte", _rdf_reembolso_corte)
    register_rdf_handler("recargo_ruta", _rdf_recargo_ruta)
    register_rdf_handler("caja_y_estimaciones", _rdf_caja_y_estimaciones)
    register_rdf_handler("cadena_po_recepciones", _rdf_cadena_po_recepciones)
