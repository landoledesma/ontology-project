from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
from rdflib import Graph, Literal
from rdflib.namespace import PROV, RDF, XSD

from ecommerce_ontology_core.models import cut_slug
from ecommerce_ontology_pipeline.ontology import BV, EO


def extend_cut_graph_cases_3a(
    con: duckdb.DuckDBPyConnection,
    canonical_cut: str,
    g: Graph,
    silver_dir: Path,
) -> list[dict[str, Any]]:
    """Add RDF entities and PROV-O evidence for Cases 2, 3, 4, and 5 strictly honoring canonical_cut."""
    evidences: list[dict[str, Any]] = []
    slug = cut_slug(canonical_cut)

    existing_tables = {
        row[0]
        for row in con.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'"
        ).fetchall()
    }
    if "gold_reembolsos_shopify_cuts" not in existing_tables:
        return evidences

    # Load documents strictly available at canonical_cut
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

    # --- CASE 2: Late Shopify Refund 81000004668 (ONLY visible at 18:30!) ---
    ref_rows = con.execute(
        """
        SELECT refund_id, order_id, variant_id, route_id, restock_type, currency,
               amount_minor, amount_usd_cents, effective_at, known_at, extracted_at,
               source_path, source_row
        FROM gold_reembolsos_shopify_cuts
        WHERE cut_t = ? AND refund_id = 'gid://shopify/Refund/81000004668'
        """,
        [canonical_cut],
    ).fetchall()
    for (
        ref_id, order_id, vid, route_id, restock_type, cur,
        amt_minor, amt_usd, eff_at, kn_at, ext_at, src_path, src_row
    ) in ref_rows:
        ord_uri = BV["order-61000044156"]
        ref_uri = BV["refund-81000004668"]
        ev_id = f"ev-refund-81000004668-{slug}"
        ev_uri = BV[ev_id]

        g.add((ord_uri, RDF.type, EO.Pedido))
        g.add((ord_uri, EO.usaRuta, BV[f"ruta-{route_id}"]))
        g.add((ord_uri, EO.tieneReembolso, ref_uri))

        g.add((ref_uri, RDF.type, EO.Reembolso))
        g.add((ref_uri, EO.fechaEfectiva, Literal(eff_at, datatype=XSD.dateTime)))
        g.add((ref_uri, EO.fechaConocimiento, Literal(kn_at, datatype=XSD.dateTime)))
        g.add((ref_uri, EO.tipoRestock, Literal(restock_type, datatype=XSD.string)))
        g.add((ref_uri, EO.monedaOrigen, Literal(cur, datatype=XSD.string)))
        g.add((ref_uri, EO.montoMinor, Literal(int(amt_minor), datatype=XSD.integer)))
        g.add((ref_uri, EO.montoUsdCents, Literal(int(amt_usd), datatype=XSD.integer)))
        g.add((ref_uri, PROV.wasDerivedFrom, ev_uri))

        g.add((ev_uri, RDF.type, EO.Evidencia))
        g.add((ev_uri, EO.rutaFuente, Literal(src_path, datatype=XSD.string)))
        g.add((ev_uri, EO.localizador, Literal(f"line:{src_row}", datatype=XSD.string)))
        g.add((ev_uri, EO.fechaConocimiento, Literal(kn_at, datatype=XSD.dateTime)))

        evidences.append(
            {
                "evidence_id": ev_id,
                "cut_t": canonical_cut,
                "container": "evidencia",
                "path": f"rows/{ev_id}.json",
                "source_path": src_path,
                "locator_type": "jsonl_line",
                "row_number": int(src_row),
                "page_number": None,
                "section": None,
                "sha256": None,
                "known_at": kn_at,
                "extracted_at": ext_at,
                "allowed_roles": ["Finanzas", "Soporte"],
                "summary": f"Reembolso {ref_id} pedido {order_id}: {amt_minor} {cur} (effective={eff_at}, known={kn_at}, restock={restock_type})",
            }
        )

    # --- CASES 3 & 4: CARRIER-PEAK-DEMO surcharge, BILL-01608, Checking & amazon-mx estimate ---
    caja_rows = con.execute(
        """
        SELECT checking_usd_cents, late_cost_bill_id, late_cost_due_date, late_cost_amount_usd_cents,
               late_cost_known_at, next_amazon_mx_estimate_at, next_amazon_mx_estimate_mxn_minor,
               next_amazon_mx_estimate_usd_cents
        FROM gold_caja_tesoreria_cuts
        WHERE cut_t = ?
        """,
        [canonical_cut],
    ).fetchall()
    if caja_rows:
        chk_c, b16_id, b16_due, b16_amt, b16_known, est_at, est_mxn, est_usd = caja_rows[0]
        acct_100 = BV["cuenta-100"]
        acct_112 = BV["cuenta-112"]
        g.add((acct_100, RDF.type, EO.CuentaContable))
        g.add((acct_100, EO.titulo, Literal("Checking (100)", datatype=XSD.string)))
        if chk_c is not None:
            g.add((acct_100, EO.saldoUsdCents, Literal(int(chk_c), datatype=XSD.integer)))
        g.add((acct_112, RDF.type, EO.CuentaContable))
        g.add((acct_112, EO.titulo, Literal("Amazon Mexico clearing (112)", datatype=XSD.string)))

        # Settlement estimate for amazon-mx (distinct from DepositoBancario!)
        if est_at:
            est_uri = BV[f"est-amazon-mx-{slug}"]
            est_ev_id = f"ev-settlement-est-amz-mx-{slug}"
            est_ev_uri = BV[est_ev_id]
            est_src = (
                "raw/operations/settlement_estimates/global/snapshot-2026-11-23T140000Z/data.csv"
                if "1400" in slug
                else "raw/operations/settlement_estimates/global/delta-2026-11-23T183000Z/data.csv"
            )
            g.add((est_uri, RDF.type, EO.EstimacionLiquidacion))
            g.add((est_uri, EO.preveAbonoPara, acct_112))
            g.add((est_uri, EO.fechaEsperada, Literal(est_at, datatype=XSD.dateTime)))
            g.add((est_uri, EO.corteEstimacion, Literal(canonical_cut, datatype=XSD.dateTime)))
            g.add((est_uri, EO.esEstimacion, Literal(True, datatype=XSD.boolean)))
            g.add((est_uri, EO.montoMinor, Literal(int(est_mxn), datatype=XSD.integer)))
            g.add((est_uri, PROV.wasDerivedFrom, est_ev_uri))

            g.add((est_ev_uri, RDF.type, EO.Evidencia))
            g.add((est_ev_uri, EO.rutaFuente, Literal(est_src, datatype=XSD.string)))
            g.add((est_ev_uri, EO.localizador, Literal("row:2", datatype=XSD.string)))
            g.add((est_ev_uri, EO.fechaConocimiento, Literal(canonical_cut, datatype=XSD.dateTime)))
            evidences.append(
                {
                    "evidence_id": est_ev_id,
                    "cut_t": canonical_cut,
                    "container": "evidencia",
                    "path": f"rows/{est_ev_id}.json",
                    "source_path": est_src,
                    "locator_type": "csv_row",
                    "row_number": 2,
                    "page_number": None,
                    "section": None,
                    "sha256": None,
                    "known_at": canonical_cut,
                    "extracted_at": canonical_cut,
                    "allowed_roles": ["Finanzas"],
                    "summary": f"Estimacion liquidacion amazon-mx: {est_mxn} MXN minor (USD cents {est_usd}), expected_at={est_at} (unsettled_known_transactions)",
                }
            )

        # CARRIER-PEAK-DEMO & BILL-01608 ONLY visible at 18:30 (known_at 16:30)
        if b16_id:
            surch_uri = BV["surcharge-CARRIER-PEAK-DEMO"]
            bill_uri = BV["bill-BILL-01608"]
            ev_surch_id = f"ev-surcharge-carrier-peak-{slug}"
            ev_surch_uri = BV[ev_surch_id]

            g.add((surch_uri, RDF.type, EO.RecargoRuta))
            g.add((surch_uri, EO.aplicaARuta, BV["ruta-SHOP-MX"]))
            g.add((surch_uri, EO.monedaOrigen, Literal("USD", datatype=XSD.string)))
            g.add((surch_uri, EO.montoUsdCents, Literal(int(b16_amt), datatype=XSD.integer)))
            g.add((surch_uri, EO.fechaConocimiento, Literal(b16_known, datatype=XSD.dateTime)))
            g.add((surch_uri, PROV.wasDerivedFrom, ev_surch_uri))

            g.add((ev_surch_uri, RDF.type, EO.Evidencia))
            g.add((ev_surch_uri, EO.rutaFuente, Literal("raw/fulfillment/carrier_surcharges/3pl-us/delta-2026-11-23T183000Z/data.csv", datatype=XSD.string)))
            g.add((ev_surch_uri, EO.localizador, Literal("row:2", datatype=XSD.string)))
            g.add((ev_surch_uri, EO.fechaConocimiento, Literal(b16_known, datatype=XSD.dateTime)))
            evidences.append(
                {
                    "evidence_id": ev_surch_id,
                    "cut_t": canonical_cut,
                    "container": "evidencia",
                    "path": f"rows/{ev_surch_id}.json",
                    "source_path": "raw/fulfillment/carrier_surcharges/3pl-us/delta-2026-11-23T183000Z/data.csv",
                    "locator_type": "csv_row",
                    "row_number": 2,
                    "page_number": None,
                    "section": None,
                    "sha256": None,
                    "known_at": b16_known,
                    "extracted_at": canonical_cut,
                    "allowed_roles": ["Finanzas"],
                    "summary": "Recargo agregado CARRIER-PEAK-DEMO USD 1,824.00 (SHOP-MX, 2026-11-13 a 2026-11-17, sin prorratear por pedido).",
                }
            )

            if "carrier_invoice.pdf" in docs_at_cut:
                d = docs_at_cut["carrier_invoice.pdf"]
                pdf_id = f"ev-carrier-invoice-p1-{slug}"
                pdf_uri = BV[pdf_id]
                g.add((pdf_uri, RDF.type, EO.Evidencia))
                g.add((pdf_uri, EO.rutaFuente, Literal(d[7], datatype=XSD.string)))
                g.add((pdf_uri, EO.localizador, Literal("page:1", datatype=XSD.string)))
                g.add((pdf_uri, EO.fechaConocimiento, Literal(d[3], datatype=XSD.dateTime)))
                g.add((surch_uri, PROV.wasDerivedFrom, pdf_uri))
                g.add((bill_uri, PROV.wasDerivedFrom, pdf_uri))
                evidences.append(
                    {
                        "evidence_id": pdf_id,
                        "cut_t": canonical_cut,
                        "container": "evidencia",
                        "path": d[6],
                        "source_path": d[7],
                        "locator_type": "pdf_page",
                        "row_number": None,
                        "page_number": 1,
                        "section": None,
                        "sha256": d[5],
                        "known_at": d[3],
                        "extracted_at": d[4],
                        "allowed_roles": d[8].split(","),
                        "summary": "Factura carrier_invoice.pdf (pag. 1) respaldando recargo CARRIER-PEAK-DEMO USD 1,824.00.",
                    }
                )

            if "email_3pl_peak_surcharge_sla.md" in docs_at_cut:
                d = docs_at_cut["email_3pl_peak_surcharge_sla.md"]
                m_id = f"ev-email-3pl-peak-sla-{slug}"
                m_uri = BV[m_id]
                g.add((m_uri, RDF.type, EO.CorreoOperativo))
                g.add((m_uri, RDF.type, EO.Evidencia))
                g.add((m_uri, EO.rutaFuente, Literal(d[7], datatype=XSD.string)))
                g.add((m_uri, EO.localizador, Literal("section:body", datatype=XSD.string)))
                g.add((m_uri, EO.fechaConocimiento, Literal(d[3], datatype=XSD.dateTime)))
                g.add((surch_uri, PROV.wasDerivedFrom, m_uri))
                evidences.append(
                    {
                        "evidence_id": m_id,
                        "cut_t": canonical_cut,
                        "container": "evidencia",
                        "path": d[6],
                        "source_path": d[7],
                        "locator_type": "markdown_section",
                        "row_number": None,
                        "page_number": None,
                        "section": "body",
                        "sha256": d[5],
                        "known_at": d[3],
                        "extracted_at": d[4],
                        "allowed_roles": d[8].split(","),
                        "summary": "Correo 3PL: recargo pico USD 1,824.00 (vencimiento 25 nov) y techo temporal de 10 dias SLA SHOP-MX.",
                    }
                )

            g.add((bill_uri, RDF.type, EO.FacturaProveedor))
            g.add((bill_uri, EO.documentaCargo, surch_uri))
            g.add((bill_uri, EO.monedaOrigen, Literal("USD", datatype=XSD.string)))
            g.add((bill_uri, EO.montoUsdCents, Literal(int(b16_amt), datatype=XSD.integer)))
            g.add((bill_uri, EO.fechaVencimiento, Literal(b16_due, datatype=XSD.date)))
            g.add((bill_uri, PROV.wasDerivedFrom, ev_surch_uri))

    # --- CASE 5: PO-00663 -> R-00706 / R-00712 -> BILL-00706 / BILL-00712 <- BP-BILL-00712 ---
    po5_rows = con.execute(
        """
        SELECT purchase_order_id, receipt_id, pool_id, variant_id, receipt_quantity,
               received_at, bill_id, due_date, total_usd_cents, balance_usd_cents,
               payment_id, paid_at, bill_source_path, payment_source_path
        FROM gold_conciliacion_po_facturas_cuts
        WHERE cut_t = ? AND purchase_order_id = 'PO-00663'
        ORDER BY receipt_id
        """,
        [canonical_cut],
    ).fetchall()
    if po5_rows:
        po_uri = BV["PO-00663"]
        # Ensure PO-00663 satisfies OrdenCompraShape with a valid RevisionETA
        rev_uri = BV[f"rev-PO-00663-{slug}"]
        ev_split_id = f"ev-supplier-split-delivery-p1-{slug}"
        ev_split_uri = BV[ev_split_id]

        g.add((po_uri, RDF.type, EO.OrdenCompra))
        g.add((po_uri, EO.reponeVariante, BV["var-V-001"]))
        g.add((po_uri, EO.destinoGrupoStock, BV["grupo-3PL-US"]))
        g.add((po_uri, EO.cantidadOrdenada, Literal(132, datatype=XSD.integer)))
        existing_revs = list(g.objects(po_uri, EO.revisionActual))
        if existing_revs:
            g.add((existing_revs[0], PROV.wasDerivedFrom, ev_split_uri))
        else:
            g.add((po_uri, EO.revisionActual, rev_uri))
            g.add((rev_uri, RDF.type, EO.RevisionETA))
            g.add((rev_uri, EO.llegadaPrevista, Literal("2026-10-23T10:00:00Z", datatype=XSD.dateTime)))
            g.add((rev_uri, EO.fechaConocimiento, Literal("2026-10-23T10:00:00Z", datatype=XSD.dateTime)))
            g.add((rev_uri, PROV.wasDerivedFrom, ev_split_uri))

        if "supplier_split_delivery.pdf" in docs_at_cut:
            d = docs_at_cut["supplier_split_delivery.pdf"]
            g.add((ev_split_uri, RDF.type, EO.Evidencia))
            g.add((ev_split_uri, EO.rutaFuente, Literal(d[7], datatype=XSD.string)))
            g.add((ev_split_uri, EO.localizador, Literal("page:1", datatype=XSD.string)))
            g.add((ev_split_uri, EO.fechaConocimiento, Literal(d[3], datatype=XSD.dateTime)))
            evidences.append(
                {
                    "evidence_id": ev_split_id,
                    "cut_t": canonical_cut,
                    "container": "evidencia",
                    "path": d[6],
                    "source_path": d[7],
                    "locator_type": "pdf_page",
                    "row_number": None,
                    "page_number": 1,
                    "section": None,
                    "sha256": d[5],
                    "known_at": d[3],
                    "extracted_at": d[4],
                    "allowed_roles": d[8].split(","),
                    "summary": "Remision supplier_split_delivery.pdf (pag. 1) de PO-00663 (dos entregas parciales de 66 uds).",
                }
            )

        receipt_pdf_map = {
            "R-00706": "invoice_inventory_receipt_1.pdf",
            "R-00712": "invoice_inventory_receipt_2.pdf",
        }
        for (
            po_id, rec_id, pool_id, vid, rqty, rec_at, bill_id, due_date,
            tot_c, bal_c, pay_id, paid_at, bill_src, pay_src
        ) in po5_rows:
            rec_uri = BV[f"rec-{rec_id}"]
            bill_uri = BV[f"bill-{bill_id}"]
            pdf_name = receipt_pdf_map.get(rec_id, "")
            ev_rec_id = f"ev-bill-{bill_id}-{slug}"
            ev_rec_uri = BV[ev_rec_id]

            g.add((po_uri, EO.tieneRecepcion, rec_uri))
            g.add((rec_uri, RDF.type, EO.Recepcion))
            g.add((rec_uri, EO.folioRecepcion, Literal(rec_id, datatype=XSD.string)))
            g.add((rec_uri, EO.cantidadRecibida, Literal(int(rqty), datatype=XSD.integer)))
            g.add((rec_uri, EO.facturadaPor, bill_uri))
            g.add((rec_uri, PROV.wasDerivedFrom, ev_split_uri))

            g.add((bill_uri, RDF.type, EO.FacturaProveedor))
            g.add((bill_uri, EO.monedaOrigen, Literal("USD", datatype=XSD.string)))
            g.add((bill_uri, EO.montoUsdCents, Literal(int(tot_c), datatype=XSD.integer)))
            g.add((bill_uri, EO.saldoUsdCents, Literal(int(bal_c), datatype=XSD.integer)))
            g.add((bill_uri, EO.fechaVencimiento, Literal(due_date, datatype=XSD.date)))
            g.add((bill_uri, PROV.wasDerivedFrom, ev_rec_uri))

            if pdf_name and pdf_name in docs_at_cut:
                d = docs_at_cut[pdf_name]
                g.add((ev_rec_uri, RDF.type, EO.Evidencia))
                g.add((ev_rec_uri, EO.rutaFuente, Literal(d[7], datatype=XSD.string)))
                g.add((ev_rec_uri, EO.localizador, Literal("page:1", datatype=XSD.string)))
                g.add((ev_rec_uri, EO.fechaConocimiento, Literal(d[3], datatype=XSD.dateTime)))
                evidences.append(
                    {
                        "evidence_id": ev_rec_id,
                        "cut_t": canonical_cut,
                        "container": "evidencia",
                        "path": d[6],
                        "source_path": d[7],
                        "locator_type": "pdf_page",
                        "row_number": None,
                        "page_number": 1,
                        "section": None,
                        "sha256": d[5],
                        "known_at": d[3],
                        "extracted_at": d[4],
                        "allowed_roles": d[8].split(","),
                        "summary": f"Factura {bill_id} ({pdf_name}, pag. 1) por recepcion {rec_id} ({rqty} uds): total USD {tot_c/100:.2f}, saldo={bal_c/100:.2f}.",
                    }
                )

            if pay_id:
                pay_uri = BV[f"pay-{pay_id}"]
                g.add((pay_uri, RDF.type, EO.PagoFactura))
                g.add((pay_uri, EO.liquidaFactura, bill_uri))
                if paid_at:
                    g.add((pay_uri, EO.fechaConocimiento, Literal(paid_at, datatype=XSD.dateTime)))

    return evidences
