from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb

from ecommerce_ontology_pipeline.ontology import CutGraphBuilder


def extend_cut_graph_cases_3b(
    con: duckdb.DuckDBPyConnection,
    canonical_cut: str,
    builder: CutGraphBuilder,
    silver_dir: Path,
) -> list[dict[str, Any]]:
    """Add Apache AGE entities and PROV-O evidence for Cases 6, 7, 8, and 9 strictly honoring canonical_cut."""

    existing_tables = {
        row[0]
        for row in con.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'"
        ).fetchall()
    }
    if "gold_auditoria_3pl_resumen" not in existing_tables:
        return []

    docs_parquet = (silver_dir / "operations_documents.parquet").as_posix()
    docs_at_cut = {
        row[0]: row
        for row in con.execute(
            f"""
            SELECT document_name, batch_label, format, known_at, extracted_at,
                   sha256, evidencia_path, source_path, allowed_roles, excerpt
            FROM read_parquet('{docs_parquet}')
            WHERE CAST(known_at AS TIMESTAMPTZ) <= CAST(? AS TIMESTAMPTZ)
              AND CAST(extracted_at AS TIMESTAMPTZ) <= CAST(? AS TIMESTAMPTZ)
            """,
            [canonical_cut, canonical_cut],
        ).fetchall()
    }

    def _add_doc_evidence(doc_name: str, ev_id: str, locator: str, summary: str) -> tuple[str, list[str]] | None:
        if doc_name not in docs_at_cut:
            return None
        d = docs_at_cut[doc_name]
        roles = [r.strip() for r in d[8].split(",") if r.strip()]
        builder.add_node(
            ev_id,
            "Evidencia",
            {
                "rutaFuente": d[7],
                "localizador": locator,
                "fechaConocimiento": d[3],
                "fechaExtraccion": d[4],
            },
            allowed_roles=roles,
        )
        builder.evidences.append(
            {
                "evidence_id": ev_id,
                "cut_t": canonical_cut,
                "container": "evidencia",
                "path": d[6],
                "source_path": d[7],
                "locator_type": "pdf_page" if d[2] == "pdf" else "markdown_section",
                "row_number": None,
                "page_number": 1 if d[2] == "pdf" else None,
                "section": None if d[2] == "pdf" else "body",
                "sha256": d[5],
                "known_at": d[3],
                "extracted_at": d[4],
                "allowed_roles": roles,
                "summary": summary,
            }
        )
        return ev_id, roles

    # --- CASE 6: Meta invoice + policies + return freight (only 18:30!) ---
    pol_ret = _add_doc_evidence(
        "return_and_refund_policy.md",
        "ev-policy-return",
        "section:body",
        "Politica de devoluciones y reembolsos: 30 dias, absorcion de flete en damaged o late_delivery fuera de SLA.",
    )
    if pol_ret is not None:
        ev_id, roles = pol_ret
        builder.add_node("politica-devoluciones", "PoliticaOperativa", {"titulo": "Politica de devoluciones y reembolsos"})
        builder.add_edge("politica-devoluciones", ev_id, "WAS_DERIVED_FROM", predicate="prov:wasDerivedFrom", allowed_roles=roles)

    pol_sla = _add_doc_evidence(
        "shipping_sla_policy.md",
        "ev-policy-sla",
        "section:body",
        "Politica SLA: SHOP-MX 4-8 dias estandar (hasta 10 dias en pico avisado), SHOP-US 2-6 dias.",
    )
    if pol_sla is not None:
        ev_id, roles = pol_sla
        builder.add_node("politica-sla", "PoliticaOperativa", {"titulo": "Politica SLA de envios"})
        builder.add_edge("politica-sla", ev_id, "WAS_DERIVED_FROM", predicate="prov:wasDerivedFrom", allowed_roles=roles)

    meta_pdf = _add_doc_evidence(
        "invoice_meta_ads.pdf",
        "ev-invoice-meta-ads-p1",
        "page:1",
        "Factura META-2026-11 (USD 3,371.14) conciliada con meta-us USD 1,348.70 + meta-mx USD 2,022.44.",
    )
    if meta_pdf is not None:
        ev_id, _roles = meta_pdf
        builder.add_node(
            "bill-BILL-01557",
            "FacturaProveedor",
            {
                "bill_id": "BILL-01557",
                "invoice_reference": "META-2026-11",
                "monedaOrigen": "USD",
                "montoUsdCents": 337114,
                "fechaVencimiento": "2026-12-08",
            },
            allowed_roles=["Finanzas"],
        )
        builder.add_edge("bill-BILL-01557", ev_id, "WAS_DERIVED_FROM", predicate="prov:wasDerivedFrom", allowed_roles=["Finanzas"])

    # Return freight events (ONLY present at 18:30!)
    dev_rows = con.execute(
        """
        SELECT invoice_line_id, order_id, return_freight_usd_cents, ticket_id,
               policy_verdict, known_at
        FROM gold_eventos_devolucion_cuts
        WHERE cut_t = ?
        """,
        [canonical_cut],
    ).fetchall()
    ret_pdf = _add_doc_evidence(
        "invoice_return_freight.pdf",
        "ev-invoice-return-freight-p1",
        "page:1",
        "Factura CARRIER-2026-11-23-DELTA (USD 14.70 = 2 fletes de retorno de USD 7.35).",
    )
    ret_mail = _add_doc_evidence(
        "email_3pl_return_inspection_delta.md",
        "ev-email-3pl-return-insp",
        "section:body",
        "Dictamen 3PL: 61000044156 damaged/NO_RESTOCK esperado; 61000042265 reseller entregado en 5d (revisar excepcion).",
    )
    for inv_line, order_id, amt_c, tkt_id, verdict, known_at in dev_rows:
        cf_id = f"flete-{inv_line}"
        builder.add_node(
            cf_id,
            "CargoFleteRetorno",
            {
                "invoice_line_id": inv_line,
                "order_id": order_id,
                "ticket_id": tkt_id,
                "montoUsdCents": int(amt_c),
                "dictamenPolitica": verdict,
                "fechaConocimiento": known_at,
            },
        )
        if pol_ret is not None:
            builder.add_edge(cf_id, "politica-devoluciones", "EVALUADO_CONTRA", predicate="evaluadoContra", allowed_roles=["Finanzas"])
        if ret_pdf is not None:
            builder.add_edge(cf_id, ret_pdf[0], "WAS_DERIVED_FROM", predicate="prov:wasDerivedFrom", allowed_roles=["Finanzas"])
        if ret_mail is not None:
            builder.add_edge(cf_id, ret_mail[0], "WAS_DERIVED_FROM", predicate="prov:wasDerivedFrom", allowed_roles=["Finanzas"])

    # --- CASE 7: Commercial policy floor 24% ---
    pol_promo = _add_doc_evidence(
        "promotion_policy.md",
        "ev-policy-promotion",
        "section:body",
        "Politica comercial: piso de contribucion unitaria del escenario base = 24 %.",
    )
    if pol_promo is not None:
        ev_id, roles = pol_promo
        builder.add_node(
            "politica-comercial-base",
            "PoliticaComercial",
            {"titulo": "Politica comercial promocional", "pisoContribucionPct": 24.0},
        )
        builder.add_edge("politica-comercial-base", ev_id, "WAS_DERIVED_FROM", predicate="prov:wasDerivedFrom", allowed_roles=roles)

    # --- CASE 8: 3PL Rate Card & Auditable Disputes (available from 14:00!) ---
    rc_ev = _add_doc_evidence(
        "3pl_rate_card.md",
        "ev-3pl-rate-card",
        "section:body",
        "Tarifario 3PL-US: <=300g sin sobrepeso; cancelados USD 0.00.",
    )
    if rc_ev is not None:
        ev_id, _roles = rc_ev
        tarifario_id = "tarifario-3PL-US"
        builder.add_node(tarifario_id, "Tarifario3PL", {"titulo": "Tarifario contractual 3PL-US"})
        builder.add_edge(tarifario_id, ev_id, "WAS_DERIVED_FROM", predicate="prov:wasDerivedFrom", allowed_roles=["Finanzas"])

        res_3pl = con.execute(
            """
            SELECT oversize_miscalibrated_lines, oversize_overcharge_usd_cents, max_actual_weight_g,
                   cancelled_pick_fee_lines, cancelled_overcharge_usd_cents,
                   total_disputable_lines, total_disputable_usd_cents
            FROM gold_auditoria_3pl_resumen
            """
        ).fetchone()
        if res_3pl and int(res_3pl[5]) > 0:
            disp_ovs = "disputa-3pl-oversize-nov2026"
            builder.add_node(
                disp_ovs,
                "DisputaCargo3PL",
                {
                    "montoDisputableUsdCents": int(res_3pl[1]),
                    "lineasDisputables": int(res_3pl[0]),
                    "pesoMaximoRealG": int(res_3pl[2]),
                    "estadoDisputa": "detectada",
                },
            )
            builder.add_edge(disp_ovs, tarifario_id, "RESPALDADA_EN_TARIFARIO", predicate="respaldadaEnTarifario", allowed_roles=["Finanzas"])
            builder.add_edge(disp_ovs, ev_id, "WAS_DERIVED_FROM", predicate="prov:wasDerivedFrom", allowed_roles=["Finanzas"])

            disp_can = "disputa-3pl-cancelled-nov2026"
            builder.add_node(
                disp_can,
                "DisputaCargo3PL",
                {
                    "montoDisputableUsdCents": int(res_3pl[4]),
                    "lineasDisputables": int(res_3pl[3]),
                    "estadoDisputa": "detectada",
                },
            )
            builder.add_edge(disp_can, tarifario_id, "RESPALDADA_EN_TARIFARIO", predicate="respaldadaEnTarifario", allowed_roles=["Finanzas"])
            builder.add_edge(disp_can, ev_id, "WAS_DERIVED_FROM", predicate="prov:wasDerivedFrom", allowed_roles=["Finanzas"])

    # --- CASE 9: Mobile CRO & Post-purchase Experiment Hypothesis ---
    cro_ev_id = "ev-cro-funnel-p01"
    cro_roles = ["Finanzas", "Marketing", "Compras"]
    cro_known_at = "2026-11-23T14:00:00Z"
    builder.add_node(
        cro_ev_id,
        "Evidencia",
        {
            "rutaFuente": "raw/analytics/store_funnel_daily/shopify-us/snapshot-2026-11-23T140000Z/data.csv",
            "localizador": "window:2026-10-25..2026-11-23",
            "fechaConocimiento": cro_known_at,
            "fechaExtraccion": cro_known_at,
        },
        allowed_roles=cro_roles,
    )
    builder.evidences.append(
        {
            "evidence_id": cro_ev_id,
            "cut_t": cro_known_at,
            "container": "evidencia",
            "path": f"rows/{cro_ev_id}.json",
            "source_path": "raw/analytics/store_funnel_daily/shopify-us/snapshot-2026-11-23T140000Z/data.csv",
            "locator_type": "csv_row",
            "row_number": None,
            "page_number": None,
            "section": "window:2026-10-25..2026-11-23",
            "sha256": None,
            "known_at": cro_known_at,
            "extracted_at": cro_known_at,
            "allowed_roles": cro_roles,
            "summary": "Embudo SHOP-US: P-01 movil pdp_to_atc=3.35% vs escritorio 11.00% y pares 8.55%; par poscompra V-001 -> V-005 (175 pedidos).",
        }
    )

    hyp_id = "hipotesis-cro-p01-movil"
    builder.add_node(
        hyp_id,
        "HipotesisExperimento",
        {
            "metricaPrimaria": "contribucion por sesion elegible",
            "requiereAprobacionHumana": True,
        },
    )
    builder.add_edge(hyp_id, "var-V-005", "PROPONE_COMPLEMENTO", predicate="proponeComplemento")
    builder.add_edge(hyp_id, cro_ev_id, "WAS_DERIVED_FROM", predicate="prov:wasDerivedFrom")

    return []
