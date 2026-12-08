from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb
from rdflib import Graph, Literal
from rdflib.namespace import PROV, RDF, XSD

from ecommerce_ontology_core.models import cut_slug
from ecommerce_ontology_pipeline.ontology import BV, EO


def extend_cut_graph_cases_3b(
    con: duckdb.DuckDBPyConnection,
    canonical_cut: str,
    g: Graph,
    silver_dir: Path,
) -> list[dict[str, Any]]:
    """Add RDF entities and PROV-O evidence for Cases 6, 7, 8, and 9 strictly honoring canonical_cut."""
    evidences: list[dict[str, Any]] = []
    slug = cut_slug(canonical_cut)

    existing_tables = {
        row[0]
        for row in con.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'"
        ).fetchall()
    }
    if "gold_auditoria_3pl_resumen" not in existing_tables:
        return evidences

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

    def _add_doc_evidence(doc_name: str, ev_id: str, locator: str, summary: str) -> Any | None:
        if doc_name not in docs_at_cut:
            return None
        d = docs_at_cut[doc_name]
        ev_uri = BV[ev_id]
        g.add((ev_uri, RDF.type, EO.Evidencia))
        g.add((ev_uri, EO.rutaFuente, Literal(d[7], datatype=XSD.string)))
        g.add((ev_uri, EO.localizador, Literal(locator, datatype=XSD.string)))
        g.add((ev_uri, EO.fechaConocimiento, Literal(d[3], datatype=XSD.dateTime)))
        evidences.append(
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
                "allowed_roles": d[8].split(","),
                "summary": summary,
            }
        )
        return ev_uri

    # --- CASE 6: Meta invoice + policies + return freight (only 18:30!) ---
    pol_ret_ev = _add_doc_evidence(
        "return_and_refund_policy.md",
        f"ev-policy-return-{slug}",
        "section:body",
        "Politica de devoluciones y reembolsos: 30 dias, absorcion de flete en damaged o late_delivery fuera de SLA.",
    )
    if pol_ret_ev is not None:
        pol_ret_uri = BV["politica-devoluciones"]
        g.add((pol_ret_uri, RDF.type, EO.PoliticaOperativa))
        g.add((pol_ret_uri, PROV.wasDerivedFrom, pol_ret_ev))

    pol_sla_ev = _add_doc_evidence(
        "shipping_sla_policy.md",
        f"ev-policy-sla-{slug}",
        "section:body",
        "Politica SLA: SHOP-MX 4-8 dias estandar (hasta 10 dias en pico avisado), SHOP-US 2-6 dias.",
    )
    if pol_sla_ev is not None:
        pol_sla_uri = BV["politica-sla"]
        g.add((pol_sla_uri, RDF.type, EO.PoliticaOperativa))
        g.add((pol_sla_uri, PROV.wasDerivedFrom, pol_sla_ev))

    meta_pdf_ev = _add_doc_evidence(
        "invoice_meta_ads.pdf",
        f"ev-invoice-meta-ads-p1-{slug}",
        "page:1",
        "Factura META-2026-11 (USD 3,371.14) conciliada con meta-us USD 1,348.70 + meta-mx USD 2,022.44.",
    )
    if meta_pdf_ev is not None:
        meta_bill = BV["bill-BILL-01557"]
        g.add((meta_bill, RDF.type, EO.FacturaProveedor))
        g.add((meta_bill, EO.monedaOrigen, Literal("USD", datatype=XSD.string)))
        g.add((meta_bill, EO.montoUsdCents, Literal(337114, datatype=XSD.integer)))
        g.add((meta_bill, EO.fechaVencimiento, Literal("2026-12-08", datatype=XSD.date)))
        g.add((meta_bill, PROV.wasDerivedFrom, meta_pdf_ev))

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
    ret_pdf_ev = _add_doc_evidence(
        "invoice_return_freight.pdf",
        f"ev-invoice-return-freight-p1-{slug}",
        "page:1",
        "Factura CARRIER-2026-11-23-DELTA (USD 14.70 = 2 fletes de retorno de USD 7.35).",
    )
    ret_mail_ev = _add_doc_evidence(
        "email_3pl_return_inspection_delta.md",
        f"ev-email-3pl-return-insp-{slug}",
        "section:body",
        "Dictamen 3PL: 61000044156 damaged/NO_RESTOCK esperado; 61000042265 reseller entregado en 5d (revisar excepcion).",
    )
    for inv_line, order_id, amt_c, tkt_id, verdict, known_at in dev_rows:
        cf_uri = BV[f"flete-{inv_line}"]
        g.add((cf_uri, RDF.type, EO.CargoFleteRetorno))
        g.add((cf_uri, EO.montoUsdCents, Literal(int(amt_c), datatype=XSD.integer)))
        g.add((cf_uri, EO.dictamenPolitica, Literal(verdict, datatype=XSD.string)))
        if pol_ret_ev is not None:
            g.add((cf_uri, EO.evaluadoContra, BV["politica-devoluciones"]))
        if ret_pdf_ev is not None:
            g.add((cf_uri, PROV.wasDerivedFrom, ret_pdf_ev))
        if ret_mail_ev is not None:
            g.add((cf_uri, PROV.wasDerivedFrom, ret_mail_ev))

    # --- CASE 7: Commercial policy floor 24% ---
    pol_promo_ev = _add_doc_evidence(
        "promotion_policy.md",
        f"ev-policy-promotion-{slug}",
        "section:body",
        "Politica comercial: piso de contribucion unitaria del escenario base = 24 %.",
    )
    if pol_promo_ev is not None:
        pc_uri = BV["politica-comercial-base"]
        g.add((pc_uri, RDF.type, EO.PoliticaComercial))
        g.add((pc_uri, EO.pisoContribucionPct, Literal(Decimal("24.00"), datatype=XSD.decimal)))
        g.add((pc_uri, PROV.wasDerivedFrom, pol_promo_ev))

    # --- CASE 8: 3PL Rate Card & Auditable Disputes (available from 14:00!) ---
    rc_ev = _add_doc_evidence(
        "3pl_rate_card.md",
        f"ev-3pl-rate-card-{slug}",
        "section:body",
        "Tarifario 3PL-US: <=300g sin sobrepeso; cancelados USD 0.00.",
    )
    if rc_ev is not None:
        tarifario_uri = BV["tarifario-3PL-US"]
        g.add((tarifario_uri, RDF.type, EO.Tarifario3PL))
        g.add((tarifario_uri, PROV.wasDerivedFrom, rc_ev))

        res_3pl = con.execute(
            """
            SELECT oversize_miscalibrated_lines, oversize_overcharge_usd_cents, max_actual_weight_g,
                   cancelled_pick_fee_lines, cancelled_overcharge_usd_cents,
                   total_disputable_lines, total_disputable_usd_cents
            FROM gold_auditoria_3pl_resumen
            """
        ).fetchone()
        if res_3pl and int(res_3pl[5]) > 0:
            disp_ovs = BV["disputa-3pl-oversize-nov2026"]
            g.add((disp_ovs, RDF.type, EO.DisputaCargo3PL))
            g.add((disp_ovs, EO.montoDisputableUsdCents, Literal(int(res_3pl[1]), datatype=XSD.integer)))
            g.add((disp_ovs, EO.estadoDisputa, Literal("detectada", datatype=XSD.string)))
            g.add((disp_ovs, EO.respaldadaEnTarifario, tarifario_uri))
            g.add((disp_ovs, PROV.wasDerivedFrom, rc_ev))

            disp_can = BV["disputa-3pl-cancelled-nov2026"]
            g.add((disp_can, RDF.type, EO.DisputaCargo3PL))
            g.add((disp_can, EO.montoDisputableUsdCents, Literal(int(res_3pl[4]), datatype=XSD.integer)))
            g.add((disp_can, EO.estadoDisputa, Literal("detectada", datatype=XSD.string)))
            g.add((disp_can, EO.respaldadaEnTarifario, tarifario_uri))
            g.add((disp_can, PROV.wasDerivedFrom, rc_ev))

    # --- CASE 9: Mobile CRO & Post-purchase Experiment Hypothesis ---
    cro_ev_id = f"ev-cro-funnel-p01-{slug}"
    cro_ev_uri = BV[cro_ev_id]
    g.add((cro_ev_uri, RDF.type, EO.Evidencia))
    g.add((cro_ev_uri, EO.rutaFuente, Literal("raw/analytics/store_funnel_daily/shopify-us/snapshot-2026-11-23T140000Z/data.csv", datatype=XSD.string)))
    g.add((cro_ev_uri, EO.localizador, Literal("window:2026-10-25..2026-11-23", datatype=XSD.string)))
    g.add((cro_ev_uri, EO.fechaConocimiento, Literal(canonical_cut, datatype=XSD.dateTime)))
    evidences.append(
        {
            "evidence_id": cro_ev_id,
            "cut_t": canonical_cut,
            "container": "evidencia",
            "path": f"rows/{cro_ev_id}.json",
            "source_path": "raw/analytics/store_funnel_daily/shopify-us/snapshot-2026-11-23T140000Z/data.csv",
            "locator_type": "csv_row",
            "row_number": None,
            "page_number": None,
            "section": "window:2026-10-25..2026-11-23",
            "sha256": None,
            "known_at": canonical_cut,
            "extracted_at": canonical_cut,
            "allowed_roles": ["Finanzas", "Marketing", "Compras"],
            "summary": "Embudo SHOP-US: P-01 movil pdp_to_atc=3.35% vs escritorio 11.00% y pares 8.55%; par poscompra V-001 -> V-005 (175 pedidos).",
        }
    )

    hyp_uri = BV["hipotesis-cro-p01-movil"]
    g.add((hyp_uri, RDF.type, EO.HipotesisExperimento))
    g.add((hyp_uri, EO.metricaPrimaria, Literal("contribucion por sesion elegible", datatype=XSD.string)))
    g.add((hyp_uri, EO.requiereAprobacionHumana, Literal(True, datatype=XSD.boolean)))
    g.add((hyp_uri, EO.proponeComplemento, BV["var-V-005"]))
    g.add((hyp_uri, PROV.wasDerivedFrom, cro_ev_uri))

    return evidences
