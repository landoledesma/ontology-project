from __future__ import annotations

import csv
import hashlib
import io
import json
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ecommerce_ontology_core.db import get_conn, run_migrations
from ecommerce_ontology_core.settings import Settings, get_settings
from ecommerce_ontology_core.storage import REQUIRED_CONTAINERS, StoragePort, get_storage


@dataclass
class BronzeIngestResult:
    batch_id: str
    zip_sha256: str
    files_verified: int
    files_uploaded: int
    raw_records_count: int
    expected_json_excluded: bool


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _count_rows(fmt: str, data: bytes) -> int | None:
    if fmt == "csv":
        text = data.decode("utf-8")
        return max(0, sum(1 for _ in csv.reader(io.StringIO(text))) - 1)
    if fmt == "tsv":
        text = data.decode("utf-8")
        return max(0, sum(1 for _ in csv.reader(io.StringIO(text), delimiter="\t")) - 1)
    if fmt == "jsonl":
        text = data.decode("utf-8")
        return sum(1 for line in text.splitlines() if line.strip())
    return None


def verify_and_ingest_bronze(
    settings: Settings | None = None,
    storage: StoragePort | None = None,
    resource_filter: set[str] | None = None,
    force_reupload: bool = False,
) -> BronzeIngestResult:
    """Verify brumaveta-raw.zip integrity against manifest.json and load into bronze container.

    CRITICAL: expected.json is NEVER uploaded to any storage container.
    """
    cfg = settings or get_settings()
    store = storage or get_storage(cfg)
    store.ensure_containers()
    run_migrations(cfg)

    zip_path = cfg.resolve_dataset_zip()
    if not zip_path.exists():
        raise FileNotFoundError(f"Dataset zip not found: {zip_path}")

    zip_sha = _sha256_file(zip_path)
    batch_id = f"brumaveta-{zip_sha[:12]}"

    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
        if "manifest.json" not in names:
            raise ValueError("manifest.json missing from dataset zip")
        manifest_bytes = zf.read("manifest.json")
        manifest: dict[str, Any] = json.loads(manifest_bytes.decode("utf-8"))
        files: list[dict[str, Any]] = manifest["files"]

        # Verify ALL manifest files in zip (hash, size, presence) before publishing anything
        verified_entries: list[tuple[dict[str, Any], bytes | None]] = []
        for entry in files:
            rel_path: str = entry["path"]
            if "expected.json" in rel_path.lower():
                raise PermissionError("manifest.json must not reference expected.json")
            if rel_path not in names:
                raise ValueError(f"Missing file from zip: {rel_path}")
            data = zf.read(rel_path)
            if len(data) != int(entry["bytes"]):
                raise ValueError(
                    f"Byte size mismatch for {rel_path}: expected {entry['bytes']}, got {len(data)}"
                )
            actual_sha = _sha256_bytes(data)
            if actual_sha != entry["sha256"]:
                raise ValueError(
                    f"SHA-256 mismatch for {rel_path}: expected {entry['sha256']}, got {actual_sha}"
                )
            counted = _count_rows(entry["format"], data)
            if counted is not None and counted != int(entry["rows"]):
                raise ValueError(
                    f"Row count mismatch for {rel_path}: expected {entry['rows']}, got {counted}"
                )
            include_upload = (
                resource_filter is None or entry["resource"] in resource_filter
            )
            verified_entries.append((entry, data if include_upload else None))

    # Check already uploaded paths in bronze to make re-runs fast & idempotent
    existing_paths: set[str] = set()
    if not force_reupload:
        existing_paths = set(store.list_paths("bronze"))

    store.write_bytes("bronze", "manifest.json", manifest_bytes)

    to_upload = [
        (entry, data)
        for entry, data in verified_entries
        if data is not None and (force_reupload or entry["path"] not in existing_paths)
    ]

    def _upload_one(item: tuple[dict[str, Any], bytes]) -> tuple[str, str]:
        entry, data = item
        uri = store.write_bytes("bronze", entry["path"], data)
        return entry["path"], uri

    uploaded_uris: dict[str, str] = {}
    if to_upload:
        with ThreadPoolExecutor(max_workers=16) as pool:
            for path_key, uri in pool.map(_upload_one, to_upload):
                uploaded_uris[path_key] = uri

    scheme = "local" if cfg.storage_backend == "local_fs" else "azblob"
    with get_conn(cfg) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO catalog.batches (
                    batch_id, store_id, dataset_name, dataset_version,
                    zip_sha256, files_count, raw_records_count, status
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, 'verified')
                ON CONFLICT (batch_id) DO UPDATE SET
                    files_count = EXCLUDED.files_count,
                    raw_records_count = EXCLUDED.raw_records_count,
                    status = 'verified',
                    ingested_at = NOW()
                """,
                (
                    batch_id,
                    cfg.default_store_id,
                    str(manifest.get("dataset", "brumaveta")),
                    str(manifest.get("version", "3")),
                    zip_sha,
                    len(files),
                    int(manifest.get("raw_records", 0)),
                ),
            )
            manifest_rows = [
                (
                    batch_id,
                    entry["path"],
                    entry["source"],
                    entry["resource"],
                    entry["account"],
                    entry["batch"],
                    entry["format"],
                    int(entry["rows"]),
                    int(entry["bytes"]),
                    entry["sha256"],
                    entry["extracted_at"],
                    uploaded_uris.get(entry["path"], f"{scheme}://bronze/{entry['path']}"),
                )
                for entry, _ in verified_entries
            ]
            cur.executemany(
                """
                INSERT INTO catalog.manifest_files (
                    batch_id, path, source, resource, account, batch_label,
                    format, rows_count, bytes_size, sha256, extracted_at, storage_uri
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (batch_id, path) DO UPDATE SET
                    sha256 = EXCLUDED.sha256,
                    storage_uri = EXCLUDED.storage_uri
                """,
                manifest_rows,
            )

    # Confirm zero expected.json in any container
    for container in REQUIRED_CONTAINERS:
        for p in store.list_paths(container):
            if "expected.json" in p.lower():
                raise RuntimeError(f"Security violation: {p} found in {container}")

    return BronzeIngestResult(
        batch_id=batch_id,
        zip_sha256=zip_sha,
        files_verified=len(verified_entries),
        files_uploaded=len(uploaded_uris),
        raw_records_count=int(manifest.get("raw_records", 0)),
        expected_json_excluded=True,
    )
