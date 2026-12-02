"""Source exports for fulfillment, the product master and planning artifacts."""
from collections import defaultdict
from datetime import date, timedelta

from operating_data import shipping_invoices
from simulation import AGED, CUTS, HERO, HERO_PO, ROUTES, START, days, fx_at, iso, merchandise_minor, usd


def tabular(writer, source, resource, account, rows, time_key, contract, *, tsv=False):
    grouped = defaultdict(list)
    for row in rows:
        when = row[time_key]
        if when and when <= CUTS[-1]:
            grouped[writer.batch(when)].append(row)
    emit = writer.tsv if tsv else writer.csv
    for batch, group in sorted(grouped.items()):
        emit(source, resource, account, batch, group, contract=contract)


def route_rows():
    for route, channel, market, _, pool, _, marketplace in ROUTES:
        yield dict(route_id=route, channel=channel, marketplace_id=marketplace, destination_country=market,
                   origin_country="US", pool_id=pool,
                   service={"SHOP-US": "carrier_domestic", "SHOP-MX": "carrier_crossborder",
                            "AMZ-US": "fba_domestic", "AMZ-MX-REMOTE": "fba_remote"}[route],
                   customer_import_payer="buyer" if market == "MX" else "not_applicable")


def purchase_versions(world):
    for po in world["purchase_orders"]:
        base = dict(purchase_order_id=po["id"], pool_id=po["pool"], variant_id=po["variant_id"],
                    supplier_id=po["supplier_id"], ordered_at=po["ordered_at"], quantity=po["qty"],
                    unit_cost_usd_cents=po["unit_cost_usd_cents"], terms_days=po["terms_days"])
        yield dict(base, expected_at=po["eta_at"], status="open", known_at=po["known_at"])
        for known, eta in po["revisions"]:
            yield dict(base, expected_at=eta, status="eta_updated", known_at=known)


def receipt_rows(world):
    for r in world["receipts"]:
        yield dict(receipt_id=r["id"], purchase_order_id=r["purchase_id"], pool_id=r["pool"],
                   variant_id=r["variant_id"], received_at=r["at"], quantity=r["qty"], known_at=r["known_at"])


def fba_snapshots(world, variants):
    for row in world["inventory_snapshots"]:
        if row["pool_id"] != "FBA-US":
            continue
        variant = variants[row["variant_id"]]
        yield {
            "sku": variant["seller_sku"], "seller-sku": variant["seller_sku"], "fnsku": variant["fnsku"],
            "asin": variant["asin"], "snapshot-date": row["snapshot_date"], "as-of": row["as_of"],
            "available": row["available"], "reserved-total-quantity": row["committed"],
            "total-quantity": row["on_hand"],
        }


def shipments(world, writer):
    for order in world["orders"]:
        if order["ship_at"] and order["ship_at"] <= CUTS[-1]:
            row = dict(shipment_id=order["shipment_id"], order_id=order["id"], route_id=order["route_id"],
                       pool_id=order["pool"], origin_country="US", destination_country=order["market"],
                       destination_region=order["region"], shipped_at=order["ship_at"])
            delivered = order["delivered_at"]
            if delivered > CUTS[-1] or writer.batch(delivered) != writer.batch(order["ship_at"]):
                yield dict(row, delivered_at="", known_at=order["ship_at"])
            if delivered <= CUTS[-1]:
                yield dict(row, delivered_at=delivered, known_at=delivered)


def import_charges(world):
    for order in world["orders"]:
        if order["status"] == "paid" and order["import_minor"]:
            yield dict(order_id=order["id"], route_id=order["route_id"], charged_to="buyer",
                       charge_category="modeled_import_charge", currency=order["currency"],
                       amount_minor=order["import_minor"], known_at=order["known_at"])


def marketing_map(world):
    for campaign in world["campaigns"]:
        for vid in campaign["variant_ids"] or [""]:
            yield dict(campaign_id=campaign["id"], platform=campaign["source"], account=campaign["account"],
                       destination_country=campaign["market"], variant_id=vid, promotion_id=campaign["promo_id"] or "",
                       active_from=campaign["start_date"], active_until=campaign["end_date"])


def targets():
    for d in days():
        if d.day != 1:
            continue
        size = 1 + (d - START).days / 4400
        for country, base in (("US", 9300000), ("MX", 5100000)):
            factor = 1.32 if d.month in (11, 12) else 1
            for name, team, amount, unit in (
                ("net_merchandise", "Comercial", round(base * factor * size), "USD_cent"),
                ("contribution", "Finanzas", round(base * factor * size * .24), "USD_cent"),
                ("priority_availability", "Compras", 9700, "bps"),
            ):
                yield dict(target_id=f"TARGET-{d:%Y%m}-{country}-{name}", period=d.strftime("%Y-%m"),
                           destination_country=country, metric=name, owner_role=team, amount=amount,
                           unit=unit, approved_at=iso(max(START, d - timedelta(days=6)), 10))


def support_events(world):
    orders = {order["id"]: order for order in world["orders"]}
    featured_refunds = {"gid://shopify/Refund/81000004472", world["demo_refund_id"]}
    sample = (refund for i, refund in enumerate(world["refunds"])
              if orders[refund["order_id"]]["channel"] == "shopify"
              and (i % 17 == 0 or refund["id"] in featured_refunds))
    descriptions = {
        "size_fit": "La talla no coincidió con el ajuste esperado.",
        "not_as_expected": "El acabado recibido se veía distinto al esperado.",
        "late_delivery": "El paquete llegó después de la fecha prevista.",
        "damaged": "Se reportó un daño al abrir el paquete.",
        "changed_mind": "El comprador solicitó devolver la pieza.",
    }
    for i, refund in enumerate(sample, 1):
        order = orders[refund["order_id"]]
        if refund["returned_at"] > CUTS[-1]:
            continue
        yield dict(
            id=f"TKT-{i:05}", external_id=refund["order_id"], status="solved", channel="web",
            order_line_id=refund["line_id"], market=order["market"], category=refund["reason"],
            subject=descriptions[refund["reason"]], created_at=refund["returned_at"], updated_at=refund["known_at"],
        )


def export_reference_documents(world, writer):
    invoices = (
        ("invoice_inventory_receipt_1", "R-00706", "2026-10-19T10:00:00Z", 93720),
        ("invoice_inventory_receipt_2", "R-00712", "2026-10-23T10:00:00Z", 93720),
        ("invoice_meta_ads", "META-2026-11", "2026-11-23T13:45:00Z", 337114),
        ("invoice_return_freight", "CARRIER-2026-11-23-DELTA", "2026-11-23T16:28:04Z", 1470),
    )
    bills = {bill["ref"]: bill for bill in world["bills"]}
    for part, reference, known_at, total in invoices:
        bill = bills[reference]
        if (bill["known_at"], bill["amount_usd_cents"]) != (known_at, total):
            raise ValueError(f"Reference invoice needs updating: {reference}")
        writer.pdf("operations", "documents", "global", writer.batch(known_at), part,
                   reference=reference, known_at=known_at, bill_total_usd_cents=total,
                   contract="Synthetic vendor invoice linked to the QuickBooks bill by reference")

    order = "PO-00663"
    received = "2026-10-23T10:00:00Z"
    receipts = {r["id"]: r for r in world["receipts"] if r["purchase_id"] == order}
    if {key: (r["qty"], r["known_at"]) for key, r in receipts.items()} != {
        "R-00706": (66, "2026-10-19T10:00:00Z"), "R-00712": (66, received),
    }:
        raise ValueError(f"Reference delivery receipt needs updating: {order}")
    writer.pdf("operations", "documents", "global", writer.batch(received), "supplier_split_delivery",
               reference=order, known_at=received,
               contract="Synthetic supplier delivery note linked to an order with two partial receipts")


def export_operations(world, writer, *, include_reference_documents):
    variants = {v["id"]: v for v in world["variants"]}
    first = writer.batch(iso(START))
    before, after = (writer.batch(cut) for cut in CUTS)
    writer.csv("catalog", "variant_mapping", "global", first, [
        dict(variant_id=v["id"], product_id=v["product_id"], sku=v["sku"], title=v["title"],
             shopify_variant_id=v["shopify_id"], shopify_inventory_item_id=v["inventory_item_id"],
             amazon_seller_sku=v["seller_sku"], asin=v["asin"], fnsku=v["fnsku"],
             amazon_mx_eligible=int(v["amazon_mx"]), cost_usd_cents=v["cost_usd_cents"], weight_g=v["weight_g"],
             valid_from=v["launch_date"])
        for v in world["variants"]
    ], contract="Internal merchandising variant master")
    writer.csv("operations", "routes", "global", first, route_rows(), contract="Internal logistics route master")
    tabular(writer, "operations", "purchase_orders", "us", purchase_versions(world), "known_at", "Buyer PO export and ETA revisions")
    tabular(writer, "operations", "receipts", "us", receipt_rows(world), "known_at", "Buyer goods receipt export")
    tabular(writer, "operations", "promotions", "global", world["promotions"], "approved_at", "Merchant promotion calendar")
    tabular(writer, "operations", "targets", "global", targets(), "approved_at", "Leadership target plan")
    writer.csv("operations", "campaign_product_mapping", "global", before, marketing_map(world),
               contract="Internal acquisition campaign mapping to products and promotions")
    writer.csv("operations", "fx", "global", before,
               [dict(date=str(day), base="USD", quote="MXN", rate=fx_at(day), source="synthetic_daily") for day in days()],
               contract="Simulated FX daily reference")
    for pool in ("3PL-US", "FBA-US"):
        tabular(writer, "fulfillment", "inventory_movements", pool.lower(),
                (row for row in world["inventory_movements"] if row["pool_id"] == pool), "known_at",
                "Internal export of on-hand and reserved movements by location")
    tabular(writer, "fulfillment", "inventory_snapshots", "3pl-us",
            (row for row in world["inventory_snapshots"] if row["pool_id"] == "3PL-US"), "known_at",
            "3PL daily snapshot incl. both current cutoffs")
    tabular(writer, "amazon", "fba_inventory_daily", "amazon-us", fba_snapshots(world, variants), "as-of",
            "Historical archive shaped as FBA inventory flat-file with synthetic collection timestamps", tsv=True)
    tabular(writer, "fulfillment", "shipments", "global", shipments(world, writer), "known_at",
            "Internal carrier and FBA dispatch register")
    tabular(writer, "fulfillment", "shipping_invoices", "3pl-us", shipping_invoices(world), "known_at",
            "Carrier invoice line extract with actual order keys")
    writer.csv("fulfillment", "carrier_surcharges", "3pl-us", after, [
        dict(reference="CARRIER-PEAK-DEMO", scope="SHOP-MX", currency="USD", amount_usd_cents=182400,
             service_period_start="2026-11-13", service_period_end="2026-11-17", known_at="2026-11-23T16:30:00Z")
    ], contract="Carrier billing extract, order linkage unavailable for aggregate peak surcharge")
    tabular(writer, "fulfillment", "import_charges", "crossborder", import_charges(world), "known_at",
            "Modeled buyer-side import charge, not a customs tariff quote")
    segments = (dict(order_id=o["id"], account=o["account"], market=o["market"], customer_key=o["customer_id"],
                     segment=o["segment"], evidence="trade_account" if o["segment"] == "reseller" else "checkout",
                     known_at=o["known_at"])
                for o in world["orders"] if o["channel"] == "shopify" and o["segment"] != "unknown")
    tabular(writer, "crm", "order_segments", "shopify-us", segments, "known_at", "Synthetic merchant CRM order segment export")
    tickets = defaultdict(list)
    for row in support_events(world):
        tickets[writer.batch(row["updated_at"])].append(row)
    for batch, records in sorted(tickets.items()):
        writer.json("support", "tickets", "shopify-us", batch, {"tickets": records}, rows=len(records),
                    contract="Synthetic support export on verified order lines; text and identifiers invented")
    for cut in CUTS:
        bucket = defaultdict(int)
        by_payout = {p["id"]: p for p in world["payouts"]}
        for event in world["payment_events"]:
            if event["known_at"] > cut:
                continue
            payout = by_payout.get(event["payout_id"])
            if payout and payout["known_at"] <= cut:
                continue
            if event["payout_expected_at"] > cut:
                key = event["account"], event["currency"], event["payout_expected_at"]
                bucket[key] += event["net_minor"]
        if bucket:
            writer.csv("operations", "settlement_estimates", "global", writer.batch(cut),
                       [dict(account=key[0], currency=key[1], expected_at=key[2], expected_net_minor=amount, known_at=cut,
                             estimate_basis="unsettled_known_transactions") for key, amount in sorted(bucket.items())],
                       contract="Internal treasury estimate, separate from paid channel settlements")
    writer.document("operations", "documents", "global", before, "promotion_policy",
                    "# Política comercial simulada\n\nPiso de contribución unitaria del escenario base: 24 %. "
                    "Comparar costos por ruta y reportar publicidad agregada por separado.\n",
                    contract="Synthetic promotion policy memo")
    writer.document("operations", "documents", "global", before, "return_and_refund_policy",
                    "# Política de devoluciones y reembolsos\n\n"
                    "- **Ventana estándar:** 30 días naturales a partir de la fecha de entrega registrada por paquetería (`delivered_at`).\n"
                    "- **Flete de retorno (`USD 7.35` en Shopify / `3PL-US`):**\n"
                    "  - **Absorbido por Taller Brumaveta:** únicamente en devoluciones por daño al recibir (`damaged`) o entrega fuera del SLA prometido (`late_delivery` verificable contra `shipping_sla_policy.md`).\n"
                    "  - **A cargo del comprador o sujeto a aprobación comercial:** devoluciones por cambio de opinión (`changed_mind`), talla/ajuste sin defecto (`size_fit`) y cuentas mayoristas/revendedores (`reseller-approved`), salvo excepción autorizada por Operaciones.\n"
                    "- **Disposición física (`restockType`):** las piezas reportadas como `damaged` se registran obligatoriamente como `NO_RESTOCK` (no reingresan a inventario vendible); las piezas devueltas íntegras pasan inspección en `3PL-US` y generan movimiento `sellable_return`.\n"
                    "- **Alcance de consulta (Soporte):** esta misma política gobierna la verificación de elegibilidad de devoluciones y reembolsos en consultas de atención al cliente.\n",
                    contract="Synthetic return and refund policy memo")
    writer.document("operations", "documents", "global", before, "shipping_sla_policy",
                    "# Política de SLA de envíos y entregas\n\n"
                    "- **Ventanas comprometidas de tránsito desde despacho (`shipped_at` a `delivered_at`):**\n"
                    "  - `SHOP-US` (`3PL-US`, doméstico): 2 a 6 días naturales.\n"
                    "  - `SHOP-MX` (`3PL-US`, transfronterizo): 4 a 8 días naturales estándar (hasta 10 días naturales en temporadas pico notificadas por el 3PL).\n"
                    "  - `AMZ-US` y `AMZ-MX-REMOTE` (`FBA-US`): 2 a 6 días naturales según calendario FBA.\n"
                    "- **Cargos de importación en México:** corren a cargo del comprador (`charged_to = buyer`) y no forman parte de la contribución del vendedor ni son reembolsables por Brumaveta salvo error de despacho.\n"
                    "- **Criterio de `late_delivery`:** una devolución con motivo `late_delivery` solo justifica absorción automática de flete de retorno cuando el tránsito observado supera la ventana comprometida de la ruta.\n",
                    contract="Synthetic shipping SLA policy memo")
    writer.document("operations", "documents", "global", after, "email_supplier_v001_batch_terms",
                    "# Correo operativo · Proveedor `SUP-FILO`\n\n"
                    "- **De:** operaciones@sup-filo.example\n"
                    "- **Para:** compras@tallerbrumaveta.example\n"
                    "- **Fecha (`known_at`):** 2026-11-23T16:00:00Z\n"
                    "- **Asunto:** Reprogramación `PO-DEMO-20261116` (`V-001`) y condiciones de lote diciembre\n"
                    "- **Referencia:** `PO-DEMO-20261116` · `V-001` (`FBA-US`)\n\n"
                    "Confirmamos el ajuste de llegada de las 120 unidades de `V-001` (*Pulsera Órbita*) del 27 de noviembre al 3 de diciembre de 2026, "
                    "respaldado en `supplier_eta_update.pdf`. Adicionalmente, para el próximo pedido de reposición de `V-001` en diciembre, "
                    "el lote mínimo (MOQ) sube de 120 a **150 unidades** con un ajuste proyectado de **+4 %** en costo unitario por recargo de talleres en cierre de año.\n",
                    contract="Synthetic operational supplier email linked to PO-DEMO-20261116")
    writer.document("operations", "documents", "global", after, "email_3pl_peak_surcharge_sla",
                    "# Correo operativo · 3PL `SUP-3PL-US`\n\n"
                    "- **De:** facturacion-ops@sup-3pl-us.example\n"
                    "- **Para:** finanzas@tallerbrumaveta.example; soporte@tallerbrumaveta.example\n"
                    "- **Fecha (`known_at`):** 2026-11-23T16:30:00Z\n"
                    "- **Asunto:** Recargo agregado Buen Fin `SHOP-MX` (`CARRIER-PEAK-DEMO`) y aviso de tránsito\n"
                    "- **Referencia:** `CARRIER-PEAK-DEMO` · `BILL-01608` · `SHOP-MX`\n\n"
                    "Adjuntamos `carrier_invoice.pdf` por el recargo agregado de temporada pico de **USD 1,824.00** correspondiente a la ruta `SHOP-MX` "
                    "del 13 al 17 de noviembre de 2026 (vencimiento 25 de noviembre). Por saturación aduanal en frontera durante el pico, los envíos `SHOP-MX` "
                    "pueden extenderse hasta el techo temporal de **10 días naturales** contemplado en `shipping_sla_policy.md`; compartir con Soporte para consultas de clientes.\n",
                    contract="Synthetic operational 3PL email linked to CARRIER-PEAK-DEMO and SHOP-MX SLA")
    writer.pdf("operations", "documents", "global", after, "supplier_eta_update",
               reference=HERO_PO, known_at="2026-11-23T16:00:00Z",
               contract="Synthetic supplier ETA notice linked by purchase-order reference")
    writer.pdf("operations", "documents", "global", after, "carrier_invoice",
               reference="CARRIER-PEAK-DEMO", known_at="2026-11-23T16:30:00Z",
               contract="Synthetic carrier invoice linked to the route-level surcharge and the QuickBooks bill reference")
    if include_reference_documents:
        export_reference_documents(world, writer)
        writer.document("operations", "documents", "global", after, "email_3pl_return_inspection_delta",
                        "# Correo operativo · Inspección de devoluciones `3PL-US`\n\n"
                        "- **De:** devoluciones@sup-3pl-us.example\n"
                        "- **Para:** finanzas@tallerbrumaveta.example; soporte@tallerbrumaveta.example\n"
                        "- **Fecha (`known_at`):** 2026-11-23T16:28:04Z\n"
                        "- **Asunto:** Dictamen físico del lote `CARRIER-2026-11-23-DELTA` (`61000044156` y `61000042265`)\n"
                        "- **Referencia:** `CARRIER-2026-11-23-DELTA` · `BILL-01507`\n\n"
                        "Resumen de inspección para los dos cargos de flete de retorno de **USD 7.35** en `invoice_return_freight.pdf`:\n"
                        "1. **Pedido `61000044156` (`V-012`, reembolso `81000004668`):** pieza recibida con daño (`damaged`); marcada como `NO_RESTOCK` conforme a `return_and_refund_policy.md` y flete de retorno absorbido por Brumaveta.\n"
                        "2. **Pedido `61000042265` (`V-029`, reembolso `81000004472`, cuenta `reseller-approved`):** pieza recibida íntegra y reincorporada como vendible (`MV-0137626`). La etiqueta prepagada se emitió bajo motivo `late_delivery`, pero el envío se entregó el 31 de octubre en **5 días** (dentro del SLA estándar de `SHOP-MX` de 4–8 días); favor confirmar con Soporte y Comercial si existió excepción aprobada para absorber los USD 7.35.\n",
                        contract="Synthetic 3PL return inspection email linked to CARRIER-2026-11-23-DELTA")


def buen_fin_comparison(world):
    costs = {variant["id"]: variant["cost_usd_cents"] for variant in world["variants"]}
    comparison = {}
    for year in (2025, 2026):
        start, end = f"{year}-11-13", f"{year}-11-17"
        cutoff = f"{year}-11-23T18:30:00Z"
        orders = {order["id"]: order for order in world["orders"]
                  if order["market"] == "MX" and order["status"] == "paid" and start <= order["at"][:10] <= end}
        by_route = {}
        for order in orders.values():
            by_route.setdefault(order["route_id"], defaultdict(int))["paid_orders"] += 1
        for entry in world["payment_events"]:
            order = orders.get(entry["order_id"])
            if not order or entry["known_at"] > cutoff:
                continue
            row = by_route[order["route_id"]]
            for key in ("gross_minor", "net_minor"):
                row[key] += usd(entry[key], entry["currency"], entry["fx_mxn_per_usd"])
        for order in orders.values():
            if order["ship_at"] and order["ship_at"] <= cutoff:
                by_route[order["route_id"]]["cogs"] += order["cogs_usd_cents"]
        for refund in world["refunds"]:
            order = orders.get(refund["order_id"])
            if order and refund["restock"] and refund["known_at"] <= cutoff:
                by_route[order["route_id"]]["cogs"] -= costs[refund["variant_id"]] * refund["qty"]
        for invoice in shipping_invoices(world):
            order = orders.get(invoice["order_id"])
            if order and invoice["known_at"] <= cutoff:
                by_route[order["route_id"]]["carrier_cost"] += invoice["amount_usd_cents"]
        media = sum(usd(row["spend_minor"], row["currency"], fx_at(date.fromisoformat(row["date"])))
                    for row in world["ad_insights"] if row["market"] == "MX" and start <= row["date"] <= end)
        # This surcharge had campaign-level date coverage but no order identifier.
        surcharge = next((bill["amount_usd_cents"] for bill in world["bills"]
                          if bill["id"] == world["demo_bill_id"] and bill["known_at"] <= cutoff), 0)
        route_values = {
            key: dict(paid_orders=row["paid_orders"], merchandise_after_refunds_usd_cents=row["gross_minor"],
                      contribution_before_media_and_aggregate_surcharges_usd_cents=(
                          row["net_minor"] - row["cogs"] - row["carrier_cost"]))
            for key, row in sorted(by_route.items())
        }
        comparison[str(year)] = dict(
            window=[start, end], cutoff=cutoff, routes=route_values,
            merchandise_after_refunds_usd_cents=sum(r["gross_minor"] for r in by_route.values()),
            market_media_usd_cents=media, aggregate_carrier_surcharge_usd_cents=surcharge,
            contribution_after_media_and_aggregate_surcharges_usd_cents=(
                sum(r["contribution_before_media_and_aggregate_surcharges_usd_cents"] for r in route_values.values())
                - media - surcharge),
        )
    return comparison


def expectations(world):
    orders = world["orders"]
    by_route = defaultdict(int)
    for order in orders:
        by_route[order["route_id"]] += 1
    mx_recent = [o for o in orders if o["route_id"] in {"SHOP-MX", "AMZ-MX-REMOTE"} and o["status"] == "paid"
                 and "2026-11-13" <= o["at"][:10] <= "2026-11-17"]
    topline = {key: {"paid_orders": sum(o["route_id"] == key for o in mx_recent),
                     "net_merchandise_before_refunds_minor": sum(merchandise_minor(o["lines"]) for o in mx_recent
                                                                 if o["route_id"] == key)}
               for key in ("SHOP-MX", "AMZ-MX-REMOTE")}
    fba = {r["as_of"]: r["available"] for r in world["inventory_snapshots"]
           if r["pool_id"] == "FBA-US" and r["variant_id"] == HERO and r["as_of"] in CUTS}
    late_refund = next(r for r in world["refunds"] if r["id"] == world["demo_refund_id"])
    late_charge = next(b for b in world["bills"] if b["id"] == world["demo_bill_id"])
    candidates = [p for p in world["payment_events"] if p["account"] == "amazon-mx" and p["known_at"] <= CUTS[-1]
                  and p["payout_expected_at"][:10] > late_charge["due_date"] and not p["payout_id"]]
    return dict(
        note="Evaluation-only fixture. Keep outside the analyst's ingestion or retrieval corpus.",
        counts=dict(orders=len(orders), order_lines=sum(len(o["lines"]) for o in orders),
                    variants=len(world["variants"]), refunds=len(world["refunds"]),
                    inventory_snapshots=len(world["inventory_snapshots"]), payouts=len(world["payouts"]),
                    ad_observations=len(world["ad_insights"]), paid_orders=sum(o["status"] == "paid" for o in orders),
                    reseller_orders=sum(o["segment"] == "reseller" for o in orders),
                    by_route=dict(sorted(by_route.items()))),
        cases=dict(shared_inventory=dict(variant=HERO, pool="FBA-US", purchase_order=HERO_PO, available_by_cut=fba,
                                         eta_before="2026-11-27T10:00:00Z", eta_after="2026-12-03T10:00:00Z"),
                   late_refund=dict(id=late_refund["id"], order_id=late_refund["order_id"], amount_minor=late_refund["amount_minor"],
                                    effective_at=late_refund["at"], known_at=late_refund["known_at"]),
                   late_cost=dict(bill=late_charge["id"], amount_usd_cents=late_charge["amount_usd_cents"],
                                  due_date=late_charge["due_date"], known_at=late_charge["known_at"],
                                  next_amazon_mx_estimate=min((p["payout_expected_at"] for p in candidates), default=None)),
                   buen_fin_2026_mx_topline=topline,
                   buen_fin_mx_comparable_cohorts=buen_fin_comparison(world), aged_variant=AGED),
    )
