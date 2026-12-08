from __future__ import annotations

import csv
import io
import json
from typing import Any

import pyarrow as pa

from ecommerce_ontology_core.settings import Settings, get_settings
from ecommerce_ontology_core.storage import StoragePort, get_storage
from ecommerce_ontology_pipeline.silver import _write_silver_parquet
from ecommerce_ontology_pipeline.silver_cases_3a import _read_many_raw


def build_silver_cases_3b(
    settings: Settings | None = None,
    storage: StoragePort | None = None,
) -> dict[str, int]:
    """Build bitemporal Silver Parquet datasets for Cases 6-9 (CRM segments, Support tickets, Reviews, 3PL Rate Card, Funnel, 3PL snapshots)."""
    cfg = settings or get_settings()
    store = storage or get_storage(cfg)

    manifest = json.loads(store.read_raw("manifest.json").decode("utf-8"))
    files: list[dict[str, Any]] = manifest["files"]

    # Map asin -> variant_id from variant_mapping
    vm_entries = [f for f in files if f["resource"] == "variant_mapping"]
    vm_text = store.read_raw(vm_entries[0]["path"]).decode("utf-8")
    asin_to_vid: dict[str, str] = {}
    for r in csv.DictReader(io.StringIO(vm_text)):
        asin_to_vid[r["asin"]] = r["variant_id"]

    needed = {
        "order_segments",
        "tickets",
        "item_review_topics",
        "3pl_rate_card",
        "store_funnel_daily",
        "inventory_snapshots",
        "targets",
        "campaign_product_mapping",
    }
    target_entries = sorted(
        [f for f in files if f["resource"] in needed],
        key=lambda x: (x["extracted_at"], x["path"]),
    )
    raw_map = _read_many_raw(store, [e["path"] for e in target_entries])

    written: dict[str, int] = {}

    # 1. crm_order_segments
    seg_rows: list[dict[str, Any]] = []
    for entry in [e for e in target_entries if e["resource"] == "order_segments"]:
        ext = entry["extracted_at"]
        path = entry["path"]
        for idx, r in enumerate(csv.DictReader(io.StringIO(raw_map[path].decode("utf-8"))), start=2):
            seg_rows.append(
                {
                    "order_id": r["order_id"],
                    "account": r["account"],
                    "market": r["market"],
                    "customer_key": r["customer_key"],
                    "segment": r["segment"],
                    "evidence": r["evidence"],
                    "known_at": r["known_at"],
                    "extracted_at": ext,
                    "source_path": path,
                    "source_row": idx,
                }
            )
    written["crm_order_segments"] = _write_silver_parquet(
        store, cfg, "crm_order_segments", seg_rows,
        pa.schema([
            ("order_id", pa.string()), ("account", pa.string()), ("market", pa.string()),
            ("customer_key", pa.string()), ("segment", pa.string()), ("evidence", pa.string()),
            ("known_at", pa.string()), ("extracted_at", pa.string()),
            ("source_path", pa.string()), ("source_row", pa.int64()),
        ]),
    )

    # 2. support_tickets
    tkt_rows: list[dict[str, Any]] = []
    for entry in [e for e in target_entries if e["resource"] == "tickets"]:
        ext = entry["extracted_at"]
        path = entry["path"]
        data = json.loads(raw_map[path].decode("utf-8"))
        for idx, t in enumerate(data.get("tickets") or [], start=1):
            tkt_rows.append(
                {
                    "ticket_id": t["id"],
                    "order_id": t["external_id"],
                    "order_line_id": t.get("order_line_id", ""),
                    "status": t.get("status", ""),
                    "channel": t.get("channel", ""),
                    "market": t.get("market", ""),
                    "category": t.get("category", ""),
                    "subject": t.get("subject", ""),
                    "effective_at": t["created_at"],
                    "known_at": t["updated_at"],
                    "extracted_at": ext,
                    "source_path": path,
                    "source_row": idx,
                }
            )
    written["support_tickets"] = _write_silver_parquet(
        store, cfg, "support_tickets", tkt_rows,
        pa.schema([
            ("ticket_id", pa.string()), ("order_id", pa.string()), ("order_line_id", pa.string()),
            ("status", pa.string()), ("channel", pa.string()), ("market", pa.string()),
            ("category", pa.string()), ("subject", pa.string()),
            ("effective_at", pa.string()), ("known_at", pa.string()), ("extracted_at", pa.string()),
            ("source_path", pa.string()), ("source_row", pa.int64()),
        ]),
    )

    # 3. amazon_item_review_topics
    rev_rows: list[dict[str, Any]] = []
    for entry in [e for e in target_entries if e["resource"] == "item_review_topics"]:
        ext = entry["extracted_at"]
        path = entry["path"]
        data = json.loads(raw_map[path].decode("utf-8"))
        asin = data.get("asin", "")
        vid = asin_to_vid.get(asin, "")
        item_name = data.get("itemName", "")
        topics = data.get("topics") or {}
        for sentiment, key in (("positive", "positiveTopics"), ("negative", "negativeTopics")):
            for item in topics.get(key) or []:
                rev_rows.append(
                    {
                        "asin": asin,
                        "variant_id": vid,
                        "item_name": item_name,
                        "sentiment": sentiment,
                        "topic": item.get("topic", ""),
                        "mentions": int((item.get("asinMetrics") or {}).get("numberOfMentions", 0)),
                        "extracted_at": ext,
                        "source_path": path,
                    }
                )
    written["amazon_item_review_topics"] = _write_silver_parquet(
        store, cfg, "amazon_item_review_topics", rev_rows,
        pa.schema([
            ("asin", pa.string()), ("variant_id", pa.string()), ("item_name", pa.string()),
            ("sentiment", pa.string()), ("topic", pa.string()), ("mentions", pa.int64()),
            ("extracted_at", pa.string()), ("source_path", pa.string()),
        ]),
    )

    # 4. operations_3pl_rate_card
    rc_rows: list[dict[str, Any]] = []
    for entry in [e for e in target_entries if e["resource"] == "3pl_rate_card"]:
        ext = entry["extracted_at"]
        path = entry["path"]
        for idx, r in enumerate(csv.DictReader(io.StringIO(raw_map[path].decode("utf-8"))), start=2):
            rc_rows.append(
                {
                    "pool_id": r["pool_id"],
                    "supplier_id": r["supplier_id"],
                    "route_id": r["route_id"],
                    "tier": r["tier"],
                    "max_weight_g": int(r["max_weight_g"]),
                    "base_min_usd_cents": int(r["base_min_usd_cents"]),
                    "base_max_usd_cents": int(r["base_max_usd_cents"]),
                    "per_unit_pick_usd_cents": int(r["per_unit_pick_usd_cents"]),
                    "surcharge_usd_cents": int(r["surcharge_usd_cents"]),
                    "applies_to_cancelled": int(r["applies_to_cancelled"]) == 1,
                    "valid_from": r["valid_from"],
                    "notes": r["notes"],
                    "extracted_at": ext,
                    "source_path": path,
                    "source_row": idx,
                }
            )
    written["operations_3pl_rate_card"] = _write_silver_parquet(
        store, cfg, "operations_3pl_rate_card", rc_rows,
        pa.schema([
            ("pool_id", pa.string()), ("supplier_id", pa.string()), ("route_id", pa.string()),
            ("tier", pa.string()), ("max_weight_g", pa.int64()),
            ("base_min_usd_cents", pa.int64()), ("base_max_usd_cents", pa.int64()),
            ("per_unit_pick_usd_cents", pa.int64()), ("surcharge_usd_cents", pa.int64()),
            ("applies_to_cancelled", pa.bool_()), ("valid_from", pa.string()),
            ("notes", pa.string()), ("extracted_at", pa.string()),
            ("source_path", pa.string()), ("source_row", pa.int64()),
        ]),
    )

    # 5. analytics_store_funnel_daily (validating funnel monotonicity!)
    fn_rows: list[dict[str, Any]] = []
    for entry in [e for e in target_entries if e["resource"] == "store_funnel_daily"]:
        ext = entry["extracted_at"]
        path = entry["path"]
        for idx, r in enumerate(csv.DictReader(io.StringIO(raw_map[path].decode("utf-8"))), start=2):
            v, atc, chk, pur = int(r["pdp_views"]), int(r["add_to_cart"]), int(r["begin_checkout"]), int(r["purchases"])
            if not (v >= atc >= chk >= pur >= 0):
                raise ValueError(f"Funnel monotonicity violated at {path}:{idx}")
            fn_rows.append(
                {
                    "date": r["date"],
                    "route_id": r["route_id"],
                    "market": r["market"],
                    "variant_id": r["variant_id"],
                    "product_id": r["product_id"],
                    "device": r["device"],
                    "pdp_views": v,
                    "add_to_cart": atc,
                    "begin_checkout": chk,
                    "purchases": pur,
                    "known_at": r["known_at"],
                    "extracted_at": ext,
                    "source_path": path,
                    "source_row": idx,
                }
            )
    written["analytics_store_funnel_daily"] = _write_silver_parquet(
        store, cfg, "analytics_store_funnel_daily", fn_rows,
        pa.schema([
            ("date", pa.string()), ("route_id", pa.string()), ("market", pa.string()),
            ("variant_id", pa.string()), ("product_id", pa.string()), ("device", pa.string()),
            ("pdp_views", pa.int64()), ("add_to_cart", pa.int64()),
            ("begin_checkout", pa.int64()), ("purchases", pa.int64()),
            ("known_at", pa.string()), ("extracted_at", pa.string()),
            ("source_path", pa.string()), ("source_row", pa.int64()),
        ]),
    )

    # 6. fulfillment_inventory_snapshots (3PL-US)
    snap_rows: list[dict[str, Any]] = []
    for entry in [e for e in target_entries if e["resource"] == "inventory_snapshots"]:
        ext = entry["extracted_at"]
        path = entry["path"]
        for idx, r in enumerate(csv.DictReader(io.StringIO(raw_map[path].decode("utf-8"))), start=2):
            snap_rows.append(
                {
                    "snapshot_date": r["snapshot_date"],
                    "as_of": r["as_of"],
                    "variant_id": r["variant_id"],
                    "pool_id": r["pool_id"],
                    "on_hand": int(r["on_hand"]),
                    "committed": int(r["committed"]),
                    "available": int(r["available"]),
                    "known_at": r["known_at"],
                    "extracted_at": ext,
                    "source_path": path,
                    "source_row": idx,
                }
            )
    written["fulfillment_inventory_snapshots"] = _write_silver_parquet(
        store, cfg, "fulfillment_inventory_snapshots", snap_rows,
        pa.schema([
            ("snapshot_date", pa.string()), ("as_of", pa.string()), ("variant_id", pa.string()),
            ("pool_id", pa.string()), ("on_hand", pa.int64()), ("committed", pa.int64()),
            ("available", pa.int64()), ("known_at", pa.string()), ("extracted_at", pa.string()),
            ("source_path", pa.string()), ("source_row", pa.int64()),
        ]),
    )

    # 7. operations_targets (monthly business goals by market & owner_role)
    tgt_rows: list[dict[str, Any]] = []
    for entry in [e for e in target_entries if e["resource"] == "targets"]:
        ext = entry["extracted_at"]
        path = entry["path"]
        for idx, r in enumerate(csv.DictReader(io.StringIO(raw_map[path].decode("utf-8"))), start=2):
            tgt_rows.append(
                {
                    "target_id": r["target_id"],
                    "period": r["period"],
                    "destination_country": r["destination_country"],
                    "metric": r["metric"],
                    "owner_role": r["owner_role"],
                    "amount": int(r["amount"]),
                    "unit": r["unit"],
                    "approved_at": r["approved_at"],
                    "extracted_at": ext,
                    "source_path": path,
                    "source_row": idx,
                }
            )
    written["operations_targets"] = _write_silver_parquet(
        store, cfg, "operations_targets", tgt_rows,
        pa.schema([
            ("target_id", pa.string()), ("period", pa.string()), ("destination_country", pa.string()),
            ("metric", pa.string()), ("owner_role", pa.string()), ("amount", pa.int64()),
            ("unit", pa.string()), ("approved_at", pa.string()), ("extracted_at", pa.string()),
            ("source_path", pa.string()), ("source_row", pa.int64()),
        ]),
    )

    # 8. operations_campaign_product_mapping
    cpm_rows: list[dict[str, Any]] = []
    for entry in [e for e in target_entries if e["resource"] == "campaign_product_mapping"]:
        ext = entry["extracted_at"]
        path = entry["path"]
        for idx, r in enumerate(csv.DictReader(io.StringIO(raw_map[path].decode("utf-8"))), start=2):
            cpm_rows.append(
                {
                    "campaign_id": r["campaign_id"],
                    "platform": r["platform"],
                    "account": r["account"],
                    "destination_country": r["destination_country"],
                    "variant_id": r.get("variant_id", ""),
                    "promotion_id": r.get("promotion_id", ""),
                    "active_from": r.get("active_from", ""),
                    "active_until": r.get("active_until", ""),
                    "extracted_at": ext,
                    "source_path": path,
                    "source_row": idx,
                }
            )
    written["operations_campaign_product_mapping"] = _write_silver_parquet(
        store, cfg, "operations_campaign_product_mapping", cpm_rows,
        pa.schema([
            ("campaign_id", pa.string()), ("platform", pa.string()), ("account", pa.string()),
            ("destination_country", pa.string()), ("variant_id", pa.string()),
            ("promotion_id", pa.string()), ("active_from", pa.string()),
            ("active_until", pa.string()), ("extracted_at", pa.string()),
            ("source_path", pa.string()), ("source_row", pa.int64()),
        ]),
    )

    return written
