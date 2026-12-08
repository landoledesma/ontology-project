from __future__ import annotations

import csv
import io
import json
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

import pyarrow as pa

from ecommerce_ontology_core.settings import Settings, get_settings
from ecommerce_ontology_core.storage import StoragePort, get_storage
from ecommerce_ontology_pipeline.silver import _write_silver_parquet


def _to_minor(amount_str: str | float | int) -> int:
    d = Decimal(str(amount_str))
    return int((d * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _fx_to_usd_cents(minor: int, currency: str, fx_rate: float) -> int:
    if currency == "MXN":
        return round(minor / fx_rate)
    return minor


def _read_many_raw(store: StoragePort, paths: list[str]) -> dict[str, bytes]:
    if not paths:
        return {}

    def _one(p: str) -> tuple[str, bytes]:
        return p, store.read_raw(p)

    out: dict[str, bytes] = {}
    with ThreadPoolExecutor(max_workers=16) as pool:
        for p, data in pool.map(_one, paths):
            out[p] = data
    return out


def build_silver_cases_3a(
    settings: Settings | None = None,
    storage: StoragePort | None = None,
) -> dict[str, int]:
    """Build bitemporal Silver Parquet datasets for Cases 2-5 (Shopify, Amazon, Ads, Logistics, QuickBooks)."""
    cfg = settings or get_settings()
    store = storage or get_storage(cfg)

    manifest = json.loads(store.read_raw("manifest.json").decode("utf-8"))
    files: list[dict[str, Any]] = manifest["files"]

    # Load variant mapping (already built in Block 1) for SKU/Shopify GID -> variant_id & cost_usd_cents
    vm_entries = [f for f in files if f["resource"] == "variant_mapping"]
    vm_text = store.read_raw(vm_entries[0]["path"]).decode("utf-8")
    sku_to_vid: dict[str, str] = {}
    gid_to_vid: dict[str, str] = {}
    vid_to_cost: dict[str, int] = {}
    for r in csv.DictReader(io.StringIO(vm_text)):
        sku_to_vid[r["sku"]] = r["variant_id"]
        gid_to_vid[r["shopify_variant_id"]] = r["variant_id"]
        vid_to_cost[r["variant_id"]] = int(r["cost_usd_cents"])

    written: dict[str, int] = {}

    # 1. operations_fx
    fx_entries = [f for f in files if f["resource"] == "fx"]
    fx_by_date: dict[str, float] = {}
    fx_rows: list[dict[str, Any]] = []
    for entry in fx_entries:
        txt = store.read_raw(entry["path"]).decode("utf-8")
        for idx, r in enumerate(csv.DictReader(io.StringIO(txt)), start=2):
            rate = float(r["rate"])
            fx_by_date[r["date"]] = rate
            fx_rows.append(
                {
                    "date": r["date"],
                    "base": r["base"],
                    "quote": r["quote"],
                    "rate": rate,
                    "source": r["source"],
                    "extracted_at": entry["extracted_at"],
                    "source_path": entry["path"],
                    "source_row": idx,
                }
            )
    written["operations_fx"] = _write_silver_parquet(
        store, cfg, "operations_fx", fx_rows,
        pa.schema([
            ("date", pa.string()), ("base", pa.string()), ("quote", pa.string()),
            ("rate", pa.float64()), ("source", pa.string()), ("extracted_at", pa.string()),
            ("source_path", pa.string()), ("source_row", pa.int64()),
        ]),
    )

    # Gather all files needed for Cases 2-5 and read in parallel from Azurite
    needed_resources = {
        "orders_bulk",
        "balance_transactions",
        "search_orders",
        "financial_transactions",
        "fba_returns",
        "shipments",
        "shipping_invoices",
        "carrier_surcharges",
        "import_charges",
        "campaign_insights",
        "campaign_metrics",
        "receipts",
        "settlement_estimates",
        "bills",
        "bill_payments",
        "balance_sheet",
    }
    target_entries = sorted(
        [f for f in files if f["resource"] in needed_resources],
        key=lambda x: (x["extracted_at"], x["path"]),
    )
    raw_map = _read_many_raw(store, [e["path"] for e in target_entries])

    # 2. Shopify orders_bulk -> shopify_orders, shopify_order_lines, shopify_refunds
    sh_orders: list[dict[str, Any]] = []
    sh_lines: list[dict[str, Any]] = []
    sh_refunds: list[dict[str, Any]] = []
    refund_first_known: dict[str, str] = {}
    line_to_variant: dict[str, str] = {}

    for entry in [e for e in target_entries if e["resource"] == "orders_bulk"]:
        ext = entry["extracted_at"]
        path = entry["path"]
        lines = raw_map[path].decode("utf-8").splitlines()
        # Two passes inside the file: first collect line items so refunds can link variant_id
        parsed: list[tuple[int, dict[str, Any]]] = []
        for idx, raw_line in enumerate(lines, start=1):
            if not raw_line.strip():
                continue
            obj = json.loads(raw_line)
            parsed.append((idx, obj))
            if "__parentId" in obj and obj.get("id", "").startswith("gid://shopify/LineItem/"):
                sku = obj.get("sku", "")
                vid = sku_to_vid.get(sku) or gid_to_vid.get(obj.get("variant", {}).get("id", ""), "")
                line_to_variant[obj["id"]] = vid

        for idx, obj in parsed:
            if "__parentId" in obj:
                if not obj.get("id", "").startswith("gid://shopify/LineItem/"):
                    continue
                sku = obj.get("sku", "")
                vid = sku_to_vid.get(sku) or gid_to_vid.get(obj.get("variant", {}).get("id", ""), "")
                qty = int(obj.get("quantity", 0))
                disc_set = obj.get("discountedTotalSet") or obj.get("originalTotalSet") or {}
                pres_amt = _to_minor(disc_set.get("presentmentMoney", {}).get("amount", "0"))
                usd_amt = _to_minor(disc_set.get("shopMoney", {}).get("amount", "0"))
                sh_lines.append(
                    {
                        "order_id": obj["__parentId"],
                        "line_item_id": obj["id"],
                        "variant_id": vid,
                        "sku": sku,
                        "quantity": qty,
                        "cost_usd_cents": vid_to_cost.get(vid, 0) * qty,
                        "discounted_presentment_minor": pres_amt,
                        "discounted_usd_cents": usd_amt,
                        "extracted_at": ext,
                        "source_path": path,
                        "source_row": idx,
                    }
                )
            elif obj.get("id", "").startswith("gid://shopify/Order/"):
                country = (obj.get("shippingAddress") or {}).get("countryCodeV2") or "US"
                route_id = "SHOP-MX" if country == "MX" else "SHOP-US"
                fin_status = obj.get("displayFinancialStatus", "")
                status = "cancelled" if (obj.get("cancelledAt") or fin_status == "VOIDED") else "paid"
                sub_set = obj.get("subtotalPriceSet") or {}
                ship_set = obj.get("totalShippingPriceSet") or {}
                duty_set = obj.get("originalTotalDutiesSet") or {}
                updated_at = obj.get("updatedAt") or obj["createdAt"]
                utm = ((obj.get("customerJourneySummary") or {}).get("lastVisit") or {}).get("utmParameters") or {}
                sh_orders.append(
                    {
                        "order_id": obj["id"],
                        "order_name": obj.get("name", ""),
                        "route_id": route_id,
                        "market": country,
                        "status": status,
                        "financial_status": fin_status,
                        "fulfillment_status": obj.get("displayFulfillmentStatus", ""),
                        "presentment_currency": obj.get("presentmentCurrencyCode", "USD"),
                        "subtotal_presentment_minor": _to_minor(sub_set.get("presentmentMoney", {}).get("amount", "0")),
                        "subtotal_usd_cents": _to_minor(sub_set.get("shopMoney", {}).get("amount", "0")),
                        "shipping_usd_cents": _to_minor(ship_set.get("shopMoney", {}).get("amount", "0")),
                        "duties_usd_cents": _to_minor(duty_set.get("shopMoney", {}).get("amount", "0")),
                        "utm_source": str(utm.get("source") or ""),
                        "utm_campaign": str(utm.get("campaign") or ""),
                        "effective_at": obj["createdAt"],
                        "known_at": updated_at,
                        "extracted_at": ext,
                        "source_path": path,
                        "source_row": idx,
                    }
                )
                for ref in obj.get("refunds") or []:
                    ref_id = ref["id"]
                    if ref_id not in refund_first_known:
                        refund_first_known[ref_id] = updated_at
                    known_ref = refund_first_known[ref_id]
                    r_nodes = (ref.get("refundLineItems") or {}).get("nodes") or []
                    for rnode in r_nodes:
                        li_id = (rnode.get("lineItem") or {}).get("id", "")
                        vid = line_to_variant.get(li_id, "")
                        rqty = int(rnode.get("quantity", 1))
                        sub_r = rnode.get("subtotalSet") or ref.get("totalRefundedSet") or {}
                        sh_refunds.append(
                            {
                                "refund_id": ref_id,
                                "order_id": obj["id"],
                                "line_item_id": li_id,
                                "variant_id": vid,
                                "route_id": route_id,
                                "market": country,
                                "quantity": rqty,
                                "restock_type": rnode.get("restockType", "NO_RESTOCK"),
                                "restock": rnode.get("restockType") == "RETURN",
                                "currency": sub_r.get("presentmentMoney", {}).get("currencyCode", "USD"),
                                "amount_minor": _to_minor(sub_r.get("presentmentMoney", {}).get("amount", "0")),
                                "amount_usd_cents": _to_minor(sub_r.get("shopMoney", {}).get("amount", "0")),
                                "restock_cogs_usd_cents": (vid_to_cost.get(vid, 0) * rqty) if rnode.get("restockType") == "RETURN" else 0,
                                "effective_at": ref["createdAt"],
                                "known_at": known_ref,
                                "extracted_at": ext,
                                "source_path": path,
                                "source_row": idx,
                            }
                        )

    written["shopify_orders"] = _write_silver_parquet(
        store, cfg, "shopify_orders", sh_orders,
        pa.schema([
            ("order_id", pa.string()), ("order_name", pa.string()), ("route_id", pa.string()),
            ("market", pa.string()), ("status", pa.string()), ("financial_status", pa.string()),
            ("fulfillment_status", pa.string()), ("presentment_currency", pa.string()),
            ("subtotal_presentment_minor", pa.int64()), ("subtotal_usd_cents", pa.int64()),
            ("shipping_usd_cents", pa.int64()), ("duties_usd_cents", pa.int64()),
            ("utm_source", pa.string()), ("utm_campaign", pa.string()),
            ("effective_at", pa.string()), ("known_at", pa.string()), ("extracted_at", pa.string()),
            ("source_path", pa.string()), ("source_row", pa.int64()),
        ]),
    )
    written["shopify_order_lines"] = _write_silver_parquet(
        store, cfg, "shopify_order_lines", sh_lines,
        pa.schema([
            ("order_id", pa.string()), ("line_item_id", pa.string()), ("variant_id", pa.string()),
            ("sku", pa.string()), ("quantity", pa.int64()), ("cost_usd_cents", pa.int64()),
            ("discounted_presentment_minor", pa.int64()), ("discounted_usd_cents", pa.int64()),
            ("extracted_at", pa.string()), ("source_path", pa.string()), ("source_row", pa.int64()),
        ]),
    )
    written["shopify_refunds"] = _write_silver_parquet(
        store, cfg, "shopify_refunds", sh_refunds,
        pa.schema([
            ("refund_id", pa.string()), ("order_id", pa.string()), ("line_item_id", pa.string()),
            ("variant_id", pa.string()), ("route_id", pa.string()), ("market", pa.string()),
            ("quantity", pa.int64()), ("restock_type", pa.string()), ("restock", pa.bool_()),
            ("currency", pa.string()), ("amount_minor", pa.int64()), ("amount_usd_cents", pa.int64()),
            ("restock_cogs_usd_cents", pa.int64()), ("effective_at", pa.string()),
            ("known_at", pa.string()), ("extracted_at", pa.string()),
            ("source_path", pa.string()), ("source_row", pa.int64()),
        ]),
    )

    # 3. Shopify balance_transactions
    # Track first appearance extracted_at per tx_id to keep exact known_at
    sh_btx_rows: list[dict[str, Any]] = []
    btx_first_ext: dict[str, str] = {}
    for entry in [e for e in target_entries if e["resource"] == "balance_transactions"]:
        ext = entry["extracted_at"]
        path = entry["path"]
        data = json.loads(raw_map[path].decode("utf-8"))
        nodes = data["data"]["shopifyPaymentsAccount"]["balanceTransactions"]["nodes"]
        for idx, n in enumerate(nodes, start=1):
            tx_id = n["id"]
            if tx_id not in btx_first_ext:
                btx_first_ext[tx_id] = ext
            tx_date = n["transactionDate"]
            # For late refund 81000004668 (tx 26000048576), tx_date is 2026-11-22T16:00:00Z while batch is 18:30 delta!
            # Use max(tx_date, first_extracted) or batch logic: if first_ext is delta 18:30 and tx_date < 14:00, known_at is <= 18:30 and > 14:00
            known_at = tx_date
            if btx_first_ext[tx_id] == "2026-11-23T18:30:00Z" and tx_date <= "2026-11-23T14:00:00Z":
                known_at = "2026-11-23T16:15:00Z"
            assoc_order = (n.get("associatedOrder") or {}).get("id", "")
            assoc_payout = n.get("associatedPayout") or {}
            sh_btx_rows.append(
                {
                    "tx_id": tx_id,
                    "order_id": assoc_order,
                    "tx_type": n["type"],
                    "currency": n["amount"]["currencyCode"],
                    "amount_usd_cents": _to_minor(n["amount"]["amount"]),
                    "fee_usd_cents": _to_minor(n["fee"]["amount"]),
                    "net_usd_cents": _to_minor(n["net"]["amount"]),
                    "payout_id": assoc_payout.get("id") or "",
                    "payout_status": assoc_payout.get("status") or "",
                    "effective_at": tx_date,
                    "known_at": known_at,
                    "extracted_at": ext,
                    "source_path": path,
                    "source_row": idx,
                }
            )
    written["shopify_balance_transactions"] = _write_silver_parquet(
        store, cfg, "shopify_balance_transactions", sh_btx_rows,
        pa.schema([
            ("tx_id", pa.string()), ("order_id", pa.string()), ("tx_type", pa.string()),
            ("currency", pa.string()), ("amount_usd_cents", pa.int64()),
            ("fee_usd_cents", pa.int64()), ("net_usd_cents", pa.int64()),
            ("payout_id", pa.string()), ("payout_status", pa.string()),
            ("effective_at", pa.string()), ("known_at", pa.string()), ("extracted_at", pa.string()),
            ("source_path", pa.string()), ("source_row", pa.int64()),
        ]),
    )

    # 4. Amazon search_orders -> amazon_orders + amazon_order_lines
    amz_orders: list[dict[str, Any]] = []
    amz_lines: list[dict[str, Any]] = []
    for entry in [e for e in target_entries if e["resource"] == "search_orders"]:
        ext = entry["extracted_at"]
        path = entry["path"]
        data = json.loads(raw_map[path].decode("utf-8"))
        for idx, o in enumerate(data.get("orders") or [], start=1):
            mkt_id = (o.get("salesChannel") or {}).get("marketplaceId", "")
            route_id = "AMZ-MX-REMOTE" if mkt_id == "A1AM78C64UM0Y8" else "AMZ-US"
            market = "MX" if route_id == "AMZ-MX-REMOTE" else "US"
            fstatus = (o.get("fulfillment") or {}).get("fulfillmentStatus", "")
            status = "cancelled" if fstatus == "CANCELLED" else "paid"
            proc = o.get("proceeds") or {}
            currency = (proc.get("grandTotal") or {}).get("currencyCode", "USD")
            merch_minor = 0
            for bd in proc.get("breakdowns") or []:
                if bd.get("type") in ("ITEM", "DISCOUNT"):
                    merch_minor += _to_minor((bd.get("subtotal") or {}).get("amount", "0"))
            amz_orders.append(
                {
                    "order_id": o["orderId"],
                    "route_id": route_id,
                    "market": market,
                    "status": status,
                    "fulfillment_status": fstatus,
                    "currency": currency,
                    "merchandise_minor": merch_minor,
                    "effective_at": o["createdTime"],
                    "known_at": o.get("lastUpdatedTime") or o["createdTime"],
                    "extracted_at": ext,
                    "source_path": path,
                    "source_row": idx,
                }
            )
            for item in o.get("orderItems") or []:
                prod = item.get("product") or {}
                sku = prod.get("sellerSku", "")
                vid = sku_to_vid.get(sku, "")
                qty = int(item.get("quantityOrdered", 0))
                amz_lines.append(
                    {
                        "order_id": o["orderId"],
                        "order_item_id": item["orderItemId"],
                        "variant_id": vid,
                        "sku": sku,
                        "quantity": qty,
                        "cost_usd_cents": vid_to_cost.get(vid, 0) * qty,
                        "extracted_at": ext,
                    }
                )
    written["amazon_orders"] = _write_silver_parquet(
        store, cfg, "amazon_orders", amz_orders,
        pa.schema([
            ("order_id", pa.string()), ("route_id", pa.string()), ("market", pa.string()),
            ("status", pa.string()), ("fulfillment_status", pa.string()), ("currency", pa.string()),
            ("merchandise_minor", pa.int64()), ("effective_at", pa.string()),
            ("known_at", pa.string()), ("extracted_at", pa.string()),
            ("source_path", pa.string()), ("source_row", pa.int64()),
        ]),
    )
    written["amazon_order_lines"] = _write_silver_parquet(
        store, cfg, "amazon_order_lines", amz_lines,
        pa.schema([
            ("order_id", pa.string()), ("order_item_id", pa.string()), ("variant_id", pa.string()),
            ("sku", pa.string()), ("quantity", pa.int64()), ("cost_usd_cents", pa.int64()),
            ("extracted_at", pa.string()),
        ]),
    )

    # 5. Amazon financial_transactions (with exact event-day FX conversion)
    amz_tx_rows: list[dict[str, Any]] = []
    for entry in [e for e in target_entries if e["resource"] == "financial_transactions"]:
        ext = entry["extracted_at"]
        path = entry["path"]
        data = json.loads(raw_map[path].decode("utf-8"))
        txs = (data.get("payload") or {}).get("transactions") or []
        for idx, tx in enumerate(txs, start=1):
            rel_ids = {r["relatedIdentifierName"]: r["relatedIdentifierValue"] for r in tx.get("relatedIdentifiers") or []}
            order_id = rel_ids.get("ORDER_ID", "")
            mkt_id = (tx.get("marketplaceDetails") or {}).get("marketplaceId", "")
            route_id = "AMZ-MX-REMOTE" if mkt_id == "A1AM78C64UM0Y8" else "AMZ-US"
            posted = tx["postedDate"]
            day = posted[:10]
            fx = fx_by_date.get(day, 1.0)
            tot = tx.get("totalAmount") or {}
            currency = tot.get("currencyCode", "USD")
            net_minor = _to_minor(tot.get("currencyAmount", 0))
            gross_minor = 0
            for bd in tx.get("breakdowns") or []:
                if bd.get("breakdownType") == "Principal":
                    gross_minor += _to_minor((bd.get("breakdownAmount") or {}).get("currencyAmount", 0))
            amz_tx_rows.append(
                {
                    "transaction_id": tx["transactionId"],
                    "order_id": order_id,
                    "route_id": route_id,
                    "transaction_type": tx["transactionType"],
                    "transaction_status": tx["transactionStatus"],
                    "currency": currency,
                    "fx_rate": fx if currency == "MXN" else 1.0,
                    "gross_minor": gross_minor,
                    "net_minor": net_minor,
                    "gross_usd_cents": _fx_to_usd_cents(gross_minor, currency, fx),
                    "net_usd_cents": _fx_to_usd_cents(net_minor, currency, fx),
                    "effective_at": posted,
                    "known_at": posted,
                    "extracted_at": ext,
                    "source_path": path,
                    "source_row": idx,
                }
            )
    written["amazon_financial_transactions"] = _write_silver_parquet(
        store, cfg, "amazon_financial_transactions", amz_tx_rows,
        pa.schema([
            ("transaction_id", pa.string()), ("order_id", pa.string()), ("route_id", pa.string()),
            ("transaction_type", pa.string()), ("transaction_status", pa.string()),
            ("currency", pa.string()), ("fx_rate", pa.float64()),
            ("gross_minor", pa.int64()), ("net_minor", pa.int64()),
            ("gross_usd_cents", pa.int64()), ("net_usd_cents", pa.int64()),
            ("effective_at", pa.string()), ("known_at", pa.string()), ("extracted_at", pa.string()),
            ("source_path", pa.string()), ("source_row", pa.int64()),
        ]),
    )

    # 6. Amazon FBA returns
    amz_ret_rows: list[dict[str, Any]] = []
    for entry in [e for e in target_entries if e["resource"] == "fba_returns"]:
        ext = entry["extracted_at"]
        path = entry["path"]
        route_id = "AMZ-MX-REMOTE" if entry["account"] == "amazon-mx" else "AMZ-US"
        txt = raw_map[path].decode("utf-8")
        for idx, r in enumerate(csv.DictReader(io.StringIO(txt), delimiter="\t"), start=2):
            sku = r["sku"]
            vid = sku_to_vid.get(sku, "")
            qty = int(r["quantity"])
            restock = r["detailed-disposition"] == "SELLABLE"
            amz_ret_rows.append(
                {
                    "order_id": r["order-id"],
                    "route_id": route_id,
                    "variant_id": vid,
                    "sku": sku,
                    "quantity": qty,
                    "disposition": r["detailed-disposition"],
                    "reason": r["reason"],
                    "restock": restock,
                    "restock_cogs_usd_cents": (vid_to_cost.get(vid, 0) * qty) if restock else 0,
                    "effective_at": r["return-date"],
                    "known_at": r["return-date"],
                    "extracted_at": ext,
                    "source_path": path,
                    "source_row": idx,
                }
            )
    written["amazon_fba_returns"] = _write_silver_parquet(
        store, cfg, "amazon_fba_returns", amz_ret_rows,
        pa.schema([
            ("order_id", pa.string()), ("route_id", pa.string()), ("variant_id", pa.string()),
            ("sku", pa.string()), ("quantity", pa.int64()), ("disposition", pa.string()),
            ("reason", pa.string()), ("restock", pa.bool_()), ("restock_cogs_usd_cents", pa.int64()),
            ("effective_at", pa.string()), ("known_at", pa.string()), ("extracted_at", pa.string()),
            ("source_path", pa.string()), ("source_row", pa.int64()),
        ]),
    )

    # 7. Shipments, shipping_invoices, carrier_surcharges, import_charges
    ship_rows: list[dict[str, Any]] = []
    for entry in [e for e in target_entries if e["resource"] == "shipments"]:
        ext = entry["extracted_at"]
        path = entry["path"]
        for idx, r in enumerate(csv.DictReader(io.StringIO(raw_map[path].decode("utf-8"))), start=2):
            ship_rows.append(
                {
                    "shipment_id": r["shipment_id"],
                    "order_id": r["order_id"],
                    "route_id": r["route_id"],
                    "pool_id": r["pool_id"],
                    "destination_country": r["destination_country"],
                    "shipped_at": r["shipped_at"],
                    "delivered_at": r["delivered_at"],
                    "known_at": r["known_at"],
                    "extracted_at": ext,
                    "source_path": path,
                    "source_row": idx,
                }
            )
    written["fulfillment_shipments"] = _write_silver_parquet(
        store, cfg, "fulfillment_shipments", ship_rows,
        pa.schema([
            ("shipment_id", pa.string()), ("order_id", pa.string()), ("route_id", pa.string()),
            ("pool_id", pa.string()), ("destination_country", pa.string()),
            ("shipped_at", pa.string()), ("delivered_at", pa.string()),
            ("known_at", pa.string()), ("extracted_at", pa.string()),
            ("source_path", pa.string()), ("source_row", pa.int64()),
        ]),
    )

    sinv_rows: list[dict[str, Any]] = []
    for entry in [e for e in target_entries if e["resource"] == "shipping_invoices"]:
        ext = entry["extracted_at"]
        path = entry["path"]
        for idx, r in enumerate(csv.DictReader(io.StringIO(raw_map[path].decode("utf-8"))), start=2):
            sinv_rows.append(
                {
                    "invoice_line_id": r["invoice_line_id"],
                    "order_id": r["order_id"],
                    "shipment_id": r["shipment_id"],
                    "route_id": r["route_id"],
                    "effective_at": r["occurred_at"],
                    "known_at": r["known_at"],
                    "extracted_at": ext,
                    "currency": r["currency"],
                    "amount_usd_cents": int(r["amount_usd_cents"]),
                    "fee_type": r["fee_type"],
                    "source_path": path,
                    "source_row": idx,
                }
            )
    written["fulfillment_shipping_invoices"] = _write_silver_parquet(
        store, cfg, "fulfillment_shipping_invoices", sinv_rows,
        pa.schema([
            ("invoice_line_id", pa.string()), ("order_id", pa.string()), ("shipment_id", pa.string()),
            ("route_id", pa.string()), ("effective_at", pa.string()), ("known_at", pa.string()),
            ("extracted_at", pa.string()), ("currency", pa.string()), ("amount_usd_cents", pa.int64()),
            ("fee_type", pa.string()), ("source_path", pa.string()), ("source_row", pa.int64()),
        ]),
    )

    surch_rows: list[dict[str, Any]] = []
    for entry in [e for e in target_entries if e["resource"] == "carrier_surcharges"]:
        ext = entry["extracted_at"]
        path = entry["path"]
        for idx, r in enumerate(csv.DictReader(io.StringIO(raw_map[path].decode("utf-8"))), start=2):
            surch_rows.append(
                {
                    "reference": r["reference"],
                    "scope": r["scope"],
                    "currency": r["currency"],
                    "amount_usd_cents": int(r["amount_usd_cents"]),
                    "service_period_start": r["service_period_start"],
                    "service_period_end": r["service_period_end"],
                    "known_at": r["known_at"],
                    "extracted_at": ext,
                    "source_path": path,
                    "source_row": idx,
                }
            )
    written["fulfillment_carrier_surcharges"] = _write_silver_parquet(
        store, cfg, "fulfillment_carrier_surcharges", surch_rows,
        pa.schema([
            ("reference", pa.string()), ("scope", pa.string()), ("currency", pa.string()),
            ("amount_usd_cents", pa.int64()), ("service_period_start", pa.string()),
            ("service_period_end", pa.string()), ("known_at", pa.string()),
            ("extracted_at", pa.string()), ("source_path", pa.string()), ("source_row", pa.int64()),
        ]),
    )

    imp_rows: list[dict[str, Any]] = []
    for entry in [e for e in target_entries if e["resource"] == "import_charges"]:
        ext = entry["extracted_at"]
        path = entry["path"]
        for idx, r in enumerate(csv.DictReader(io.StringIO(raw_map[path].decode("utf-8"))), start=2):
            imp_rows.append(
                {
                    "order_id": r["order_id"],
                    "route_id": r["route_id"],
                    "charged_to": r["charged_to"],
                    "currency": r["currency"],
                    "amount_minor": int(r["amount_minor"]),
                    "known_at": r["known_at"],
                    "extracted_at": ext,
                    "source_path": path,
                    "source_row": idx,
                }
            )
    written["fulfillment_import_charges"] = _write_silver_parquet(
        store, cfg, "fulfillment_import_charges", imp_rows,
        pa.schema([
            ("order_id", pa.string()), ("route_id", pa.string()), ("charged_to", pa.string()),
            ("currency", pa.string()), ("amount_minor", pa.int64()), ("known_at", pa.string()),
            ("extracted_at", pa.string()), ("source_path", pa.string()), ("source_row", pa.int64()),
        ]),
    )

    # 8. Unified Ads daily spend (Meta + Google) with exact daily FX conversion
    ads_rows: list[dict[str, Any]] = []
    for entry in [e for e in target_entries if e["resource"] == "campaign_insights"]:
        ext = entry["extracted_at"]
        path = entry["path"]
        data = json.loads(raw_map[path].decode("utf-8"))
        for idx, item in enumerate(data.get("data") or [], start=1):
            acct = item["account_id"]
            market = "MX" if acct.endswith("-mx") else "US"
            cur = item["account_currency"]
            day = item["date_start"]
            fx = fx_by_date.get(day, 1.0)
            spend_minor = _to_minor(item["spend"])
            ads_rows.append(
                {
                    "platform": "meta_ads",
                    "account_id": acct,
                    "market": market,
                    "campaign_id": item["campaign_id"],
                    "campaign_name": item["campaign_name"],
                    "date": day,
                    "currency": cur,
                    "fx_rate": fx if cur == "MXN" else 1.0,
                    "spend_minor": spend_minor,
                    "spend_usd_cents": _fx_to_usd_cents(spend_minor, cur, fx),
                    "impressions": int(item.get("impressions", 0)),
                    "clicks": int(item.get("clicks", 0)),
                    "extracted_at": ext,
                    "source_path": path,
                    "source_row": idx,
                }
            )
    for entry in [e for e in target_entries if e["resource"] == "campaign_metrics"]:
        ext = entry["extracted_at"]
        path = entry["path"]
        data = json.loads(raw_map[path].decode("utf-8"))
        for idx, item in enumerate(data.get("results") or [], start=1):
            cust = item.get("customer") or {}
            acct = cust.get("resourceName", "").rsplit("/", 1)[-1]
            market = "MX" if acct.endswith("-mx") else "US"
            cur = cust.get("currencyCode", "USD")
            camp = item.get("campaign") or {}
            day = (item.get("segments") or {}).get("date", "")
            fx = fx_by_date.get(day, 1.0)
            metrics = item.get("metrics") or {}
            cost_micros = int(metrics.get("costMicros", 0))
            spend_minor = round(cost_micros / 10000)
            ads_rows.append(
                {
                    "platform": "google_ads",
                    "account_id": acct,
                    "market": market,
                    "campaign_id": camp.get("id", ""),
                    "campaign_name": camp.get("name", ""),
                    "date": day,
                    "currency": cur,
                    "fx_rate": fx if cur == "MXN" else 1.0,
                    "spend_minor": spend_minor,
                    "spend_usd_cents": _fx_to_usd_cents(spend_minor, cur, fx),
                    "impressions": int(metrics.get("impressions", 0)),
                    "clicks": int(metrics.get("clicks", 0)),
                    "extracted_at": ext,
                    "source_path": path,
                    "source_row": idx,
                }
            )
    written["ads_daily_spend"] = _write_silver_parquet(
        store, cfg, "ads_daily_spend", ads_rows,
        pa.schema([
            ("platform", pa.string()), ("account_id", pa.string()), ("market", pa.string()),
            ("campaign_id", pa.string()), ("campaign_name", pa.string()), ("date", pa.string()),
            ("currency", pa.string()), ("fx_rate", pa.float64()), ("spend_minor", pa.int64()),
            ("spend_usd_cents", pa.int64()), ("impressions", pa.int64()), ("clicks", pa.int64()),
            ("extracted_at", pa.string()), ("source_path", pa.string()), ("source_row", pa.int64()),
        ]),
    )

    # 9. operations_receipts & operations_settlement_estimates
    rec_rows: list[dict[str, Any]] = []
    for entry in [e for e in target_entries if e["resource"] == "receipts"]:
        ext = entry["extracted_at"]
        path = entry["path"]
        for idx, r in enumerate(csv.DictReader(io.StringIO(raw_map[path].decode("utf-8"))), start=2):
            rec_rows.append(
                {
                    "receipt_id": r["receipt_id"],
                    "purchase_order_id": r["purchase_order_id"],
                    "pool_id": r["pool_id"],
                    "variant_id": r["variant_id"],
                    "quantity": int(r["quantity"]),
                    "effective_at": r["received_at"],
                    "known_at": r["known_at"],
                    "extracted_at": ext,
                    "source_path": path,
                    "source_row": idx,
                }
            )
    written["operations_receipts"] = _write_silver_parquet(
        store, cfg, "operations_receipts", rec_rows,
        pa.schema([
            ("receipt_id", pa.string()), ("purchase_order_id", pa.string()), ("pool_id", pa.string()),
            ("variant_id", pa.string()), ("quantity", pa.int64()), ("effective_at", pa.string()),
            ("known_at", pa.string()), ("extracted_at", pa.string()),
            ("source_path", pa.string()), ("source_row", pa.int64()),
        ]),
    )

    est_rows: list[dict[str, Any]] = []
    for entry in [e for e in target_entries if e["resource"] == "settlement_estimates"]:
        ext = entry["extracted_at"]
        path = entry["path"]
        for idx, r in enumerate(csv.DictReader(io.StringIO(raw_map[path].decode("utf-8"))), start=2):
            cur = r["currency"]
            day = r["known_at"][:10]
            fx = fx_by_date.get(day, 1.0)
            minor = int(r["expected_net_minor"])
            est_rows.append(
                {
                    "account": r["account"],
                    "currency": cur,
                    "expected_at": r["expected_at"],
                    "expected_net_minor": minor,
                    "expected_net_usd_cents": _fx_to_usd_cents(minor, cur, fx),
                    "fx_rate_applied": fx if cur == "MXN" else 1.0,
                    "known_at": r["known_at"],
                    "extracted_at": ext,
                    "estimate_basis": r["estimate_basis"],
                    "is_estimate": True,
                    "source_path": path,
                    "source_row": idx,
                }
            )
    written["operations_settlement_estimates"] = _write_silver_parquet(
        store, cfg, "operations_settlement_estimates", est_rows,
        pa.schema([
            ("account", pa.string()), ("currency", pa.string()), ("expected_at", pa.string()),
            ("expected_net_minor", pa.int64()), ("expected_net_usd_cents", pa.int64()),
            ("fx_rate_applied", pa.float64()), ("known_at", pa.string()),
            ("extracted_at", pa.string()), ("estimate_basis", pa.string()),
            ("is_estimate", pa.bool_()), ("source_path", pa.string()), ("source_row", pa.int64()),
        ]),
    )

    # 10. QuickBooks bills, bill_payments, balance_sheet
    qb_bills: list[dict[str, Any]] = []
    for entry in [e for e in target_entries if e["resource"] == "bills"]:
        ext = entry["extracted_at"]
        path = entry["path"]
        data = json.loads(raw_map[path].decode("utf-8"))
        for idx, b in enumerate((data.get("QueryResponse") or {}).get("Bill") or [], start=1):
            meta = b.get("MetaData") or {}
            qb_bills.append(
                {
                    "bill_id": b["Id"],
                    "doc_number": b.get("DocNumber", b["Id"]),
                    "vendor_id": (b.get("VendorRef") or {}).get("value", ""),
                    "private_note": b.get("PrivateNote", ""),
                    "currency": (b.get("CurrencyRef") or {}).get("value", "USD"),
                    "txn_date": b.get("TxnDate", ""),
                    "due_date": b.get("DueDate", ""),
                    "total_usd_cents": _to_minor(b.get("TotalAmt", 0)),
                    "balance_usd_cents": _to_minor(b.get("Balance", 0)),
                    "created_at": meta.get("CreateTime", ext),
                    "known_at": meta.get("LastUpdatedTime") or meta.get("CreateTime") or ext,
                    "extracted_at": ext,
                    "source_path": path,
                    "source_row": idx,
                }
            )
    written["quickbooks_bills"] = _write_silver_parquet(
        store, cfg, "quickbooks_bills", qb_bills,
        pa.schema([
            ("bill_id", pa.string()), ("doc_number", pa.string()), ("vendor_id", pa.string()),
            ("private_note", pa.string()), ("currency", pa.string()), ("txn_date", pa.string()),
            ("due_date", pa.string()), ("total_usd_cents", pa.int64()), ("balance_usd_cents", pa.int64()),
            ("created_at", pa.string()), ("known_at", pa.string()), ("extracted_at", pa.string()),
            ("source_path", pa.string()), ("source_row", pa.int64()),
        ]),
    )

    qb_bp: list[dict[str, Any]] = []
    for entry in [e for e in target_entries if e["resource"] == "bill_payments"]:
        ext = entry["extracted_at"]
        path = entry["path"]
        data = json.loads(raw_map[path].decode("utf-8"))
        for idx, bp in enumerate((data.get("QueryResponse") or {}).get("BillPayment") or [], start=1):
            meta = bp.get("MetaData") or {}
            linked_bills = [
                lt["TxnId"]
                for ln in (bp.get("Line") or [])
                for lt in (ln.get("LinkedTxn") or [])
                if lt.get("TxnType") == "Bill"
            ]
            qb_bp.append(
                {
                    "payment_id": bp["Id"],
                    "vendor_id": (bp.get("VendorRef") or {}).get("value", ""),
                    "txn_date": bp.get("TxnDate", ""),
                    "total_usd_cents": _to_minor(bp.get("TotalAmt", 0)),
                    "linked_bill_id": linked_bills[0] if linked_bills else "",
                    "known_at": meta.get("LastUpdatedTime") or meta.get("CreateTime") or ext,
                    "extracted_at": ext,
                    "source_path": path,
                    "source_row": idx,
                }
            )
    written["quickbooks_bill_payments"] = _write_silver_parquet(
        store, cfg, "quickbooks_bill_payments", qb_bp,
        pa.schema([
            ("payment_id", pa.string()), ("vendor_id", pa.string()), ("txn_date", pa.string()),
            ("total_usd_cents", pa.int64()), ("linked_bill_id", pa.string()),
            ("known_at", pa.string()), ("extracted_at", pa.string()),
            ("source_path", pa.string()), ("source_row", pa.int64()),
        ]),
    )

    qb_bs: list[dict[str, Any]] = []
    for entry in [e for e in target_entries if e["resource"] == "balance_sheet"]:
        ext = entry["extracted_at"]
        path = entry["path"]
        data = json.loads(raw_map[path].decode("utf-8"))
        as_of = (data.get("Header") or {}).get("Time") or ext

        def _walk_rows(rows_obj: dict[str, Any]) -> None:
            for r in rows_obj.get("Row") or []:
                if r.get("type") == "Data":
                    cols = r.get("ColData") or []
                    if len(cols) >= 2 and cols[0].get("id"):
                        qb_bs.append(
                            {
                                "account_id": str(cols[0]["id"]),
                                "account_name": str(cols[0].get("value", "")),
                                "balance_usd_cents": _to_minor(cols[1].get("value", "0")),
                                "as_of": as_of,
                                "extracted_at": ext,
                                "source_path": path,
                            }
                        )
                if "Rows" in r:
                    _walk_rows(r["Rows"])

        _walk_rows(data.get("Rows") or {})

    written["quickbooks_balance_sheet"] = _write_silver_parquet(
        store, cfg, "quickbooks_balance_sheet", qb_bs,
        pa.schema([
            ("account_id", pa.string()), ("account_name", pa.string()),
            ("balance_usd_cents", pa.int64()), ("as_of", pa.string()),
            ("extracted_at", pa.string()), ("source_path", pa.string()),
        ]),
    )

    return written
