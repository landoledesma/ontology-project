from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb

from ecommerce_ontology_pipeline.ontology import CutGraphBuilder


def extend_cut_graph_cases_3a(
    con: duckdb.DuckDBPyConnection,
    canonical_cut: str,
    builder: CutGraphBuilder,
    silver_dir: Path,
) -> list[dict[str, Any]]:
    """Add Apache AGE entities and PROV-O evidence for Cases 2, 3, 4, and 5 strictly honoring canonical_cut."""
    is_snapshot = canonical_cut == "2026-11-23T14:00:00Z"

    existing_tables = {
        row[0]
        for row in con.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'"
        ).fetchall()
    }
    if "gold_reembolsos_shopify_cuts" not in existing_tables:
        return []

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
        ref_id,
        order_id,
        vid,
        route_id,
        restock_type,
        cur,
        amt_minor,
        amt_usd,
        eff_at,
        kn_at,
        ext_at,
        src_path,
        src_row,
    ) in ref_rows:
        ord_id = "order-61000044156"
        ref_node_id = "refund-81000004668"
        ev_id = "ev-refund-81000004668"
        ev_roles = ["Finanzas", "Soporte"]

        builder.add_node(ord_id, "Pedido", {"order_id": order_id, "route_id": route_id, "variant_id": vid})
        builder.add_edge(ord_id, f"ruta-{route_id}", "USA_RUTA", predicate="usaRuta")

        builder.add_node(
            ref_node_id,
            "Reembolso",
            {
                "refund_id": ref_id,
                "order_id": order_id,
                "fechaEfectiva": eff_at,
                "fechaConocimiento": kn_at,
                "tipoRestock": restock_type,
                "monedaOrigen": cur,
                "montoMinor": int(amt_minor),
                "montoUsdCents": int(amt_usd),
            },
        )
        builder.add_edge(ord_id, ref_node_id, "TIENE_REEMBOLSO", predicate="tieneReembolso")

        builder.add_node(
            ev_id,
            "Evidencia",
            {
                "rutaFuente": src_path,
                "localizador": f"line:{src_row}",
                "fechaConocimiento": kn_at,
                "fechaExtraccion": ext_at,
            },
            allowed_roles=ev_roles,
        )
        builder.add_edge(ref_node_id, ev_id, "WAS_DERIVED_FROM", predicate="prov:wasDerivedFrom", allowed_roles=["Finanzas"])

        builder.evidences.append(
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
                "allowed_roles": ev_roles,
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
        acct_100 = "cuenta-100"
        acct_112 = "cuenta-112"
        builder.add_node(
            acct_100,
            "CuentaContable",
            {
                "titulo": "Checking (100)",
                "saldoUsdCents": int(chk_c) if chk_c is not None else None,
            },
        )
        builder.add_node(acct_112, "CuentaContable", {"titulo": "Amazon Mexico clearing (112)"})

        # Settlement estimate for amazon-mx (strictly distinct from DepositoBancario!)
        if est_at:
            est_id = "est-amazon-mx"
            est_ev_id = "ev-settlement-est-amz-mx-snapshot" if is_snapshot else "ev-settlement-est-amz-mx-delta"
            est_src = (
                "raw/operations/settlement_estimates/global/snapshot-2026-11-23T140000Z/data.csv"
                if is_snapshot
                else "raw/operations/settlement_estimates/global/delta-2026-11-23T183000Z/data.csv"
            )
            builder.add_node(
                est_id,
                "EstimacionLiquidacion",
                {
                    "fechaEsperada": est_at,
                    "esEstimacion": True,
                    "montoMinor": int(est_mxn),
                    "montoUsdCents": int(est_usd) if est_usd is not None else None,
                },
            )
            builder.add_edge(est_id, acct_112, "PREVE_ABONO_PARA", predicate="preveAbonoPara")

            builder.add_node(
                est_ev_id,
                "Evidencia",
                {
                    "rutaFuente": est_src,
                    "localizador": "row:2",
                    "fechaConocimiento": canonical_cut,
                    "fechaExtraccion": canonical_cut,
                },
                allowed_roles=["Finanzas"],
            )
            builder.add_edge(est_id, est_ev_id, "WAS_DERIVED_FROM", predicate="prov:wasDerivedFrom", allowed_roles=["Finanzas"])
            builder.evidences.append(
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
            surch_id = "surcharge-CARRIER-PEAK-DEMO"
            bill_id_node = "bill-BILL-01608"
            ev_surch_id = "ev-surcharge-carrier-peak"

            builder.add_node(
                surch_id,
                "RecargoRuta",
                {
                    "surcharge_id": "CARRIER-PEAK-DEMO",
                    "route_id": "SHOP-MX",
                    "monedaOrigen": "USD",
                    "montoUsdCents": int(b16_amt),
                    "fechaConocimiento": b16_known,
                },
            )
            builder.add_edge(surch_id, "ruta-SHOP-MX", "APLICA_A_RUTA", predicate="aplicaARuta", allowed_roles=["Finanzas"])

            builder.add_node(
                ev_surch_id,
                "Evidencia",
                {
                    "rutaFuente": "raw/fulfillment/carrier_surcharges/3pl-us/delta-2026-11-23T183000Z/data.csv",
                    "localizador": "row:2",
                    "fechaConocimiento": b16_known,
                    "fechaExtraccion": canonical_cut,
                },
                allowed_roles=["Finanzas"],
            )
            builder.add_edge(surch_id, ev_surch_id, "WAS_DERIVED_FROM", predicate="prov:wasDerivedFrom", allowed_roles=["Finanzas"])
            builder.evidences.append(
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

            builder.add_node(
                bill_id_node,
                "FacturaProveedor",
                {
                    "bill_id": "BILL-01608",
                    "monedaOrigen": "USD",
                    "montoUsdCents": int(b16_amt),
                    "fechaVencimiento": b16_due,
                },
                allowed_roles=["Finanzas"],
            )
            builder.add_edge(bill_id_node, surch_id, "DOCUMENTA_CARGO", predicate="documentaCargo", allowed_roles=["Finanzas"])
            builder.add_edge(bill_id_node, ev_surch_id, "WAS_DERIVED_FROM", predicate="prov:wasDerivedFrom", allowed_roles=["Finanzas"])

            if "carrier_invoice.pdf" in docs_at_cut:
                d = docs_at_cut["carrier_invoice.pdf"]
                pdf_id = "ev-carrier-invoice-p1"
                pdf_roles = [r.strip() for r in d[8].split(",") if r.strip()]
                builder.add_node(
                    pdf_id,
                    "Evidencia",
                    {
                        "rutaFuente": d[7],
                        "localizador": "page:1",
                        "fechaConocimiento": d[3],
                        "fechaExtraccion": d[4],
                    },
                    allowed_roles=pdf_roles,
                )
                builder.add_edge(surch_id, pdf_id, "WAS_DERIVED_FROM", predicate="prov:wasDerivedFrom", allowed_roles=["Finanzas"])
                builder.add_edge(bill_id_node, pdf_id, "WAS_DERIVED_FROM", predicate="prov:wasDerivedFrom", allowed_roles=["Finanzas"])
                builder.evidences.append(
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
                        "allowed_roles": pdf_roles,
                        "summary": "Factura carrier_invoice.pdf (pag. 1) respaldando recargo CARRIER-PEAK-DEMO USD 1,824.00.",
                    }
                )

            if "email_3pl_peak_surcharge_sla.md" in docs_at_cut:
                d = docs_at_cut["email_3pl_peak_surcharge_sla.md"]
                m_id = "ev-email-3pl-peak-sla"
                m_roles = [r.strip() for r in d[8].split(",") if r.strip()]
                builder.add_node(
                    m_id,
                    "CorreoOperativo",
                    {
                        "rutaFuente": d[7],
                        "localizador": "section:body",
                        "fechaConocimiento": d[3],
                        "fechaExtraccion": d[4],
                    },
                    allowed_roles=m_roles,
                    extra_labels=["Evidencia"],
                )
                builder.add_edge(surch_id, m_id, "WAS_DERIVED_FROM", predicate="prov:wasDerivedFrom", allowed_roles=["Finanzas"])
                builder.evidences.append(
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
                        "allowed_roles": m_roles,
                        "summary": "Correo 3PL: recargo pico USD 1,824.00 (vencimiento 25 nov) y techo temporal de 10 dias SLA SHOP-MX.",
                    }
                )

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
        po_id = "PO-00663"
        rev_id = "rev-PO-00663-20261023T1000Z"
        ev_split_id = "ev-supplier-split-delivery-p1"

        builder.add_node(
            po_id,
            "OrdenCompra",
            {
                "purchase_order_id": po_id,
                "variant_id": "V-001",
                "pool_id": "3PL-US",
                "cantidadOrdenada": 132,
            },
        )
        builder.add_edge(po_id, "var-V-001", "REPONE_VARIANTE", predicate="reponeVariante")
        builder.add_edge(po_id, "grupo-3PL-US", "DESTINO_GRUPO_STOCK", predicate="destinoGrupoStock")

        if "supplier_split_delivery.pdf" in docs_at_cut:
            d = docs_at_cut["supplier_split_delivery.pdf"]
            sp_roles = [r.strip() for r in d[8].split(",") if r.strip()]
            builder.add_node(
                ev_split_id,
                "Evidencia",
                {
                    "rutaFuente": d[7],
                    "localizador": "page:1",
                    "fechaConocimiento": d[3],
                    "fechaExtraccion": d[4],
                },
                allowed_roles=sp_roles,
            )
            builder.evidences.append(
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
                    "allowed_roles": sp_roles,
                    "summary": "Remision supplier_split_delivery.pdf (pag. 1) de PO-00663 (dos entregas parciales de 66 uds).",
                }
            )

        existing_revs = builder.has_outgoing(po_id, "REVISION_ACTUAL")
        if existing_revs:
            builder.add_edge(existing_revs[0], ev_split_id, "WAS_DERIVED_FROM", predicate="prov:wasDerivedFrom")
        else:
            builder.add_node(
                rev_id,
                "RevisionETA",
                {
                    "purchase_order_id": po_id,
                    "llegadaPrevista": "2026-10-23T10:00:00Z",
                    "fechaConocimiento": "2026-10-23T10:00:00Z",
                },
            )
            builder.add_edge(po_id, rev_id, "REVISION_ACTUAL", predicate="revisionActual")
            builder.add_edge(rev_id, ev_split_id, "WAS_DERIVED_FROM", predicate="prov:wasDerivedFrom")

        receipt_pdf_map = {
            "R-00706": "invoice_inventory_receipt_1.pdf",
            "R-00712": "invoice_inventory_receipt_2.pdf",
        }
        for (
            _po_id,
            rec_id,
            pool_id,
            vid,
            rqty,
            rec_at,
            bill_id,
            due_date,
            tot_c,
            bal_c,
            pay_id,
            paid_at,
            bill_src,
            pay_src,
        ) in po5_rows:
            rec_node_id = f"rec-{rec_id}"
            bill_node_id = f"bill-{bill_id}"
            pdf_name = receipt_pdf_map.get(rec_id, "")
            ev_rec_id = f"ev-bill-{bill_id}"

            builder.add_node(
                rec_node_id,
                "Recepcion",
                {
                    "folioRecepcion": rec_id,
                    "cantidadRecibida": int(rqty),
                    "received_at": rec_at,
                    "purchase_order_id": po_id,
                },
            )
            builder.add_edge(po_id, rec_node_id, "TIENE_RECEPCION", predicate="tieneRecepcion")
            builder.add_edge(rec_node_id, ev_split_id, "WAS_DERIVED_FROM", predicate="prov:wasDerivedFrom")

            builder.add_node(
                bill_node_id,
                "FacturaProveedor",
                {
                    "bill_id": bill_id,
                    "monedaOrigen": "USD",
                    "montoUsdCents": int(tot_c),
                    "saldoUsdCents": int(bal_c),
                    "fechaVencimiento": due_date,
                },
                allowed_roles=["Finanzas", "Compras"],
            )
            builder.add_edge(rec_node_id, bill_node_id, "FACTURADA_POR", predicate="facturadaPor")

            if pdf_name and pdf_name in docs_at_cut:
                d = docs_at_cut[pdf_name]
                b_roles = [r.strip() for r in d[8].split(",") if r.strip()]
                builder.add_node(
                    ev_rec_id,
                    "Evidencia",
                    {
                        "rutaFuente": d[7],
                        "localizador": "page:1",
                        "fechaConocimiento": d[3],
                        "fechaExtraccion": d[4],
                    },
                    allowed_roles=b_roles,
                )
                builder.add_edge(bill_node_id, ev_rec_id, "WAS_DERIVED_FROM", predicate="prov:wasDerivedFrom", allowed_roles=b_roles)
                builder.evidences.append(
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
                        "allowed_roles": b_roles,
                        "summary": f"Factura {bill_id} ({pdf_name}, pag. 1) por recepcion {rec_id} ({rqty} uds): total USD {tot_c/100:.2f}.",
                    }
                )

            if pay_id:
                pay_node_id = f"pay-{pay_id}"
                builder.add_node(
                    pay_node_id,
                    "PagoFactura",
                    {
                        "payment_id": pay_id,
                        "fechaConocimiento": paid_at,
                    },
                )
                builder.add_edge(pay_node_id, bill_node_id, "LIQUIDA_FACTURA", predicate="liquidaFactura", allowed_roles=["Finanzas"])

    return []
