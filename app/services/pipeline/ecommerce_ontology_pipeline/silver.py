from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from dataclasses import dataclass
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from pypdf import PdfReader

from ecommerce_ontology_core.db import get_conn
from ecommerce_ontology_core.settings import Settings, get_settings
from ecommerce_ontology_core.storage import StoragePort, get_storage

BLOCK1_RESOURCES: set[str] = {
    "variant_mapping",
    "routes",
    "remote_fulfillment_eligibility",
    "fba_inventory_daily",
    "inventory_movements",
    "fba_customer_shipments",
    "promotions",
    "purchase_orders",
    "documents",
}


@dataclass
class SilverBuildSummary:
    tables_written: dict[str, int]
    evidence_files_copied: int


def _table_to_parquet_bytes(table: pa.Table) -> bytes:
    buf = io.BytesIO()
    pq.write_table(table, buf, compression="snappy")
    return buf.getvalue()


def _write_silver_parquet(
    store: StoragePort,
    cfg: Settings,
    name: str,
    rows: list[dict[str, Any]],
    schema: pa.Schema,
) -> int:
    table = pa.Table.from_pylist(rows, schema=schema)
    data = _table_to_parquet_bytes(table)
    path = f"{name}.parquet"
    uri = store.write_bytes("silver", path, data)
    sha = hashlib.sha256(data).hexdigest()
    with get_conn(cfg) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO catalog.published_datasets (
                    layer, dataset_name, version, cut_t, storage_uri, row_count, sha256
                )
                VALUES ('silver', %s, 'v1', 'all', %s, %s, %s)
                ON CONFLICT (layer, dataset_name, cut_t) DO UPDATE SET
                    storage_uri = EXCLUDED.storage_uri,
                    row_count = EXCLUDED.row_count,
                    sha256 = EXCLUDED.sha256,
                    published_at = NOW()
                """,
                (name, uri, len(rows), sha),
            )
    return len(rows)


def _extract_doc_known_at(filename: str, text: str, extracted_at: str) -> str:
    # Check markdown metadata line or PDF Known at / Issued / Date line
    m = re.search(r"known_at[^\d]*(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z)", text, re.I)
    if m:
        return m.group(1)
    if filename in ("supplier_eta_update.pdf", "email_supplier_v001_batch_terms.md"):
        return "2026-11-23T16:00:00Z"
    if filename in ("carrier_invoice.pdf", "email_3pl_peak_surcharge_sla.md"):
        return "2026-11-23T16:30:00Z"
    if filename in ("invoice_return_freight.pdf", "email_3pl_return_inspection_delta.md"):
        return "2026-11-23T16:28:04Z"
    if filename == "invoice_meta_ads.pdf":
        return "2026-11-23T13:45:00Z"
    return extracted_at


def _doc_allowed_roles(filename: str) -> list[str]:
    low = filename.lower()
    if low in ("supplier_eta_update.pdf", "email_supplier_v001_batch_terms.md"):
        return ["Finanzas", "Compras"]
    if low in (
        "invoice_inventory_receipt_1.pdf",
        "invoice_inventory_receipt_2.pdf",
        "supplier_split_delivery.pdf",
    ):
        return ["Finanzas", "Compras"]
    if low in ("carrier_invoice.pdf", "invoice_return_freight.pdf", "invoice_meta_ads.pdf", "3pl_rate_card.md"):
        return ["Finanzas"]
    if low in (
        "return_and_refund_policy.md",
        "shipping_sla_policy.md",
        "email_3pl_peak_surcharge_sla.md",
        "email_3pl_return_inspection_delta.md",
    ):
        return ["Finanzas", "Compras", "Marketing", "Soporte"]
    if low == "promotion_policy.md":
        return ["Finanzas", "Compras", "Marketing"]
    return ["Finanzas"]


def build_silver_block1(
    settings: Settings | None = None,
    storage: StoragePort | None = None,
) -> SilverBuildSummary:
    """Transform Bronze files for Block 1 (Compras V-001) into bitemporal Silver Parquet + sanitized evidencia."""
    cfg = settings or get_settings()
    store = storage or get_storage(cfg)

    manifest = json.loads(store.read_raw("manifest.json").decode("utf-8"))
    files: list[dict[str, Any]] = manifest["files"]

    tables_written: dict[str, int] = {}

    # 1. catalog_variant_mapping
    vm_rows: list[dict[str, Any]] = []
    for entry in [f for f in files if f["resource"] == "variant_mapping"]:
        text = store.read_raw(entry["path"]).decode("utf-8")
        for idx, row in enumerate(csv.DictReader(io.StringIO(text)), start=2):
            vm_rows.append(
                {
                    "variant_id": row["variant_id"],
                    "product_id": row["product_id"],
                    "sku": row["sku"],
                    "title": row["title"],
                    "shopify_variant_id": row["shopify_variant_id"],
                    "shopify_inventory_item_id": row["shopify_inventory_item_id"],
                    "amazon_seller_sku": row["amazon_seller_sku"],
                    "asin": row["asin"],
                    "fnsku": row["fnsku"],
                    "amazon_mx_eligible": int(row["amazon_mx_eligible"]) == 1,
                    "cost_usd_cents": int(row["cost_usd_cents"]),
                    "weight_g": int(row["weight_g"]),
                    "valid_from": row["valid_from"],
                    "extracted_at": entry["extracted_at"],
                    "source_path": entry["path"],
                    "source_row": idx,
                }
            )
    tables_written["catalog_variant_mapping"] = _write_silver_parquet(
        store,
        cfg,
        "catalog_variant_mapping",
        vm_rows,
        pa.schema(
            [
                ("variant_id", pa.string()),
                ("product_id", pa.string()),
                ("sku", pa.string()),
                ("title", pa.string()),
                ("shopify_variant_id", pa.string()),
                ("shopify_inventory_item_id", pa.string()),
                ("amazon_seller_sku", pa.string()),
                ("asin", pa.string()),
                ("fnsku", pa.string()),
                ("amazon_mx_eligible", pa.bool_()),
                ("cost_usd_cents", pa.int64()),
                ("weight_g", pa.int64()),
                ("valid_from", pa.string()),
                ("extracted_at", pa.string()),
                ("source_path", pa.string()),
                ("source_row", pa.int64()),
            ]
        ),
    )

    sku_to_variant = {r["sku"]: r["variant_id"] for r in vm_rows}

    # 2. operations_routes
    route_rows: list[dict[str, Any]] = []
    for entry in [f for f in files if f["resource"] == "routes"]:
        text = store.read_raw(entry["path"]).decode("utf-8")
        for idx, row in enumerate(csv.DictReader(io.StringIO(text)), start=2):
            route_rows.append(
                {
                    "route_id": row["route_id"],
                    "channel": row["channel"],
                    "marketplace_id": row["marketplace_id"],
                    "destination_country": row["destination_country"],
                    "origin_country": row["origin_country"],
                    "pool_id": row["pool_id"],
                    "service": row["service"],
                    "customer_import_payer": row["customer_import_payer"],
                    "extracted_at": entry["extracted_at"],
                    "source_path": entry["path"],
                    "source_row": idx,
                }
            )
    tables_written["operations_routes"] = _write_silver_parquet(
        store,
        cfg,
        "operations_routes",
        route_rows,
        pa.schema(
            [
                ("route_id", pa.string()),
                ("channel", pa.string()),
                ("marketplace_id", pa.string()),
                ("destination_country", pa.string()),
                ("origin_country", pa.string()),
                ("pool_id", pa.string()),
                ("service", pa.string()),
                ("customer_import_payer", pa.string()),
                ("extracted_at", pa.string()),
                ("source_path", pa.string()),
                ("source_row", pa.int64()),
            ]
        ),
    )

    # 3. amazon_remote_fulfillment_eligibility
    elig_rows: list[dict[str, Any]] = []
    for entry in [f for f in files if f["resource"] == "remote_fulfillment_eligibility"]:
        text = store.read_raw(entry["path"]).decode("utf-8")
        for idx, row in enumerate(csv.DictReader(io.StringIO(text), delimiter="\t"), start=2):
            sku = row["Merchant SKU"]
            elig_rows.append(
                {
                    "variant_id": sku_to_variant.get(sku, ""),
                    "sku": sku,
                    "asin": row["ASIN"],
                    "product_name": row["Product name"],
                    "offer_status": row["Offer status"],
                    "more_details": row["More Details"],
                    "extracted_at": entry["extracted_at"],
                    "source_path": entry["path"],
                    "source_row": idx,
                }
            )
    tables_written["amazon_remote_fulfillment_eligibility"] = _write_silver_parquet(
        store,
        cfg,
        "amazon_remote_fulfillment_eligibility",
        elig_rows,
        pa.schema(
            [
                ("variant_id", pa.string()),
                ("sku", pa.string()),
                ("asin", pa.string()),
                ("product_name", pa.string()),
                ("offer_status", pa.string()),
                ("more_details", pa.string()),
                ("extracted_at", pa.string()),
                ("source_path", pa.string()),
                ("source_row", pa.int64()),
            ]
        ),
    )

    # 4. amazon_fba_inventory_daily
    fba_inv_rows: list[dict[str, Any]] = []
    for entry in [f for f in files if f["resource"] == "fba_inventory_daily"]:
        text = store.read_raw(entry["path"]).decode("utf-8")
        for idx, row in enumerate(csv.DictReader(io.StringIO(text), delimiter="\t"), start=2):
            sku = row["sku"]
            fba_inv_rows.append(
                {
                    "variant_id": sku_to_variant.get(sku, ""),
                    "pool_id": "FBA-US",
                    "sku": sku,
                    "fnsku": row["fnsku"],
                    "asin": row["asin"],
                    "snapshot_date": row["snapshot-date"],
                    "effective_at": row["as-of"],
                    "known_at": row["as-of"],
                    "extracted_at": entry["extracted_at"],
                    "available": int(row["available"]),
                    "reserved": int(row["reserved-total-quantity"]),
                    "on_hand": int(row["total-quantity"]),
                    "source_path": entry["path"],
                    "source_row": idx,
                }
            )
    tables_written["amazon_fba_inventory_daily"] = _write_silver_parquet(
        store,
        cfg,
        "amazon_fba_inventory_daily",
        fba_inv_rows,
        pa.schema(
            [
                ("variant_id", pa.string()),
                ("pool_id", pa.string()),
                ("sku", pa.string()),
                ("fnsku", pa.string()),
                ("asin", pa.string()),
                ("snapshot_date", pa.string()),
                ("effective_at", pa.string()),
                ("known_at", pa.string()),
                ("extracted_at", pa.string()),
                ("available", pa.int64()),
                ("reserved", pa.int64()),
                ("on_hand", pa.int64()),
                ("source_path", pa.string()),
                ("source_row", pa.int64()),
            ]
        ),
    )

    # 5. fulfillment_inventory_movements (all pools: FBA-US and 3PL-US)
    mv_rows: list[dict[str, Any]] = []
    for entry in [f for f in files if f["resource"] == "inventory_movements"]:
        text = store.read_raw(entry["path"]).decode("utf-8")
        for idx, row in enumerate(csv.DictReader(io.StringIO(text)), start=2):
            mv_rows.append(
                {
                    "movement_id": row["movement_id"],
                    "effective_at": row["occurred_at"],
                    "known_at": row["known_at"],
                    "extracted_at": entry["extracted_at"],
                    "pool_id": row["pool_id"],
                    "variant_id": row["variant_id"],
                    "movement_type": row["movement_type"],
                    "on_hand_delta": int(row["on_hand_delta"]),
                    "committed_delta": int(row["committed_delta"]),
                    "reference_id": row["reference_id"],
                    "source_path": entry["path"],
                    "source_row": idx,
                }
            )
    tables_written["fulfillment_inventory_movements"] = _write_silver_parquet(
        store,
        cfg,
        "fulfillment_inventory_movements",
        mv_rows,
        pa.schema(
            [
                ("movement_id", pa.string()),
                ("effective_at", pa.string()),
                ("known_at", pa.string()),
                ("extracted_at", pa.string()),
                ("pool_id", pa.string()),
                ("variant_id", pa.string()),
                ("movement_type", pa.string()),
                ("on_hand_delta", pa.int64()),
                ("committed_delta", pa.int64()),
                ("reference_id", pa.string()),
                ("source_path", pa.string()),
                ("source_row", pa.int64()),
            ]
        ),
    )

    # 6. amazon_fba_customer_shipments
    ship_rows: list[dict[str, Any]] = []
    for entry in [f for f in files if f["resource"] == "fba_customer_shipments"]:
        route_id = "AMZ-US" if entry["account"] == "amazon-us" else "AMZ-MX-REMOTE"
        text = store.read_raw(entry["path"]).decode("utf-8")
        for idx, row in enumerate(csv.DictReader(io.StringIO(text), delimiter="\t"), start=2):
            sku = row["sku"]
            ship_rows.append(
                {
                    "amazon_order_id": row["amazon-order-id"],
                    "route_id": route_id,
                    "pool_id": row["fulfillment-center-id"] or "FBA-US",
                    "variant_id": sku_to_variant.get(sku, ""),
                    "sku": sku,
                    "fnsku": row["fnsku"],
                    "asin": row["asin"],
                    "quantity": int(row["quantity"]),
                    "currency": row["currency"],
                    "effective_at": row["shipment-date"],
                    "known_at": row["shipment-date"],
                    "extracted_at": entry["extracted_at"],
                    "source_path": entry["path"],
                    "source_row": idx,
                }
            )
    tables_written["amazon_fba_customer_shipments"] = _write_silver_parquet(
        store,
        cfg,
        "amazon_fba_customer_shipments",
        ship_rows,
        pa.schema(
            [
                ("amazon_order_id", pa.string()),
                ("route_id", pa.string()),
                ("pool_id", pa.string()),
                ("variant_id", pa.string()),
                ("sku", pa.string()),
                ("fnsku", pa.string()),
                ("asin", pa.string()),
                ("quantity", pa.int64()),
                ("currency", pa.string()),
                ("effective_at", pa.string()),
                ("known_at", pa.string()),
                ("extracted_at", pa.string()),
                ("source_path", pa.string()),
                ("source_row", pa.int64()),
            ]
        ),
    )

    # 7. operations_promotions
    promo_rows: list[dict[str, Any]] = []
    for entry in [f for f in files if f["resource"] == "promotions"]:
        text = store.read_raw(entry["path"]).decode("utf-8")
        for idx, row in enumerate(csv.DictReader(io.StringIO(text)), start=2):
            promo_rows.append(
                {
                    "promotion_id": row["promotion_id"],
                    "name": row["name"],
                    "channel": row["channel"],
                    "destination_country": row["destination_country"],
                    "variant_id": row["variant_id"],
                    "start_at": row["start_at"],
                    "end_at": row["end_at"],
                    "discount_bps": int(row["discount_bps"]),
                    "effective_at": row["start_at"],
                    "known_at": row["approved_at"],
                    "extracted_at": entry["extracted_at"],
                    "source_path": entry["path"],
                    "source_row": idx,
                }
            )
    tables_written["operations_promotions"] = _write_silver_parquet(
        store,
        cfg,
        "operations_promotions",
        promo_rows,
        pa.schema(
            [
                ("promotion_id", pa.string()),
                ("name", pa.string()),
                ("channel", pa.string()),
                ("destination_country", pa.string()),
                ("variant_id", pa.string()),
                ("start_at", pa.string()),
                ("end_at", pa.string()),
                ("discount_bps", pa.int64()),
                ("effective_at", pa.string()),
                ("known_at", pa.string()),
                ("extracted_at", pa.string()),
                ("source_path", pa.string()),
                ("source_row", pa.int64()),
            ]
        ),
    )

    # 8. operations_purchase_orders
    po_rows: list[dict[str, Any]] = []
    for entry in [f for f in files if f["resource"] == "purchase_orders"]:
        text = store.read_raw(entry["path"]).decode("utf-8")
        for idx, row in enumerate(csv.DictReader(io.StringIO(text)), start=2):
            po_rows.append(
                {
                    "purchase_order_id": row["purchase_order_id"],
                    "pool_id": row["pool_id"],
                    "variant_id": row["variant_id"],
                    "supplier_id": row["supplier_id"],
                    "ordered_at": row["ordered_at"],
                    "quantity": int(row["quantity"]),
                    "unit_cost_usd_cents": int(row["unit_cost_usd_cents"]),
                    "terms_days": int(row["terms_days"]),
                    "expected_at": row["expected_at"],
                    "status": row["status"],
                    "effective_at": row["ordered_at"],
                    "known_at": row["known_at"],
                    "extracted_at": entry["extracted_at"],
                    "source_path": entry["path"],
                    "source_row": idx,
                }
            )
    tables_written["operations_purchase_orders"] = _write_silver_parquet(
        store,
        cfg,
        "operations_purchase_orders",
        po_rows,
        pa.schema(
            [
                ("purchase_order_id", pa.string()),
                ("pool_id", pa.string()),
                ("variant_id", pa.string()),
                ("supplier_id", pa.string()),
                ("ordered_at", pa.string()),
                ("quantity", pa.int64()),
                ("unit_cost_usd_cents", pa.int64()),
                ("terms_days", pa.int64()),
                ("expected_at", pa.string()),
                ("status", pa.string()),
                ("effective_at", pa.string()),
                ("known_at", pa.string()),
                ("extracted_at", pa.string()),
                ("source_path", pa.string()),
                ("source_row", pa.int64()),
            ]
        ),
    )

    # 9. Sanitized documents copied from bronze -> evidencia + metadata parquet
    doc_rows: list[dict[str, Any]] = []
    evidence_copied = 0
    for entry in [f for f in files if f["resource"] == "documents"]:
        raw_bytes = store.read_raw(entry["path"])
        filename = entry["path"].rsplit("/", 1)[-1]
        evidencia_path = f"documents/{entry['batch']}/{filename}"
        store.write_bytes("evidencia", evidencia_path, raw_bytes)
        evidence_copied += 1

        extracted_text = ""
        page_count = 1
        if entry["format"] == "pdf":
            reader = PdfReader(io.BytesIO(raw_bytes))
            page_count = len(reader.pages)
            page_texts = [p.extract_text() or "" for p in reader.pages]
            extracted_text = "\n---PAGE---\n".join(page_texts)
            # Also store sanitized extracted text sidecar for fast page lookup
            store.write_bytes(
                "evidencia",
                f"documents/{entry['batch']}/{filename}.pages.json",
                json.dumps(
                    {
                        "filename": filename,
                        "source_path": entry["path"],
                        "pages": {str(i + 1): txt for i, txt in enumerate(page_texts)},
                    },
                    ensure_ascii=False,
                    indent=2,
                ).encode("utf-8"),
            )
        else:
            extracted_text = raw_bytes.decode("utf-8", errors="replace")

        known_at = _extract_doc_known_at(filename, extracted_text, entry["extracted_at"])
        doc_rows.append(
            {
                "document_name": filename,
                "batch_label": entry["batch"],
                "format": entry["format"],
                "page_count": page_count,
                "known_at": known_at,
                "extracted_at": entry["extracted_at"],
                "sha256": entry["sha256"],
                "evidencia_path": evidencia_path,
                "source_path": entry["path"],
                "allowed_roles": ",".join(_doc_allowed_roles(filename)),
                "excerpt": extracted_text[:1000],
            }
        )

    tables_written["operations_documents"] = _write_silver_parquet(
        store,
        cfg,
        "operations_documents",
        doc_rows,
        pa.schema(
            [
                ("document_name", pa.string()),
                ("batch_label", pa.string()),
                ("format", pa.string()),
                ("page_count", pa.int64()),
                ("known_at", pa.string()),
                ("extracted_at", pa.string()),
                ("sha256", pa.string()),
                ("evidencia_path", pa.string()),
                ("source_path", pa.string()),
                ("allowed_roles", pa.string()),
                ("excerpt", pa.string()),
            ]
        ),
    )

    return SilverBuildSummary(
        tables_written=tables_written,
        evidence_files_copied=evidence_copied,
    )
