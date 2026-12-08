"""Build a reproducible raw source bucket for the Ecommerce Ontology POC."""
from argparse import ArgumentParser
from calendar import monthrange
from datetime import date
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo
import csv
import hashlib
import json
import os

from commerce_exports import export_commerce
from finance_marketing import export_finance_marketing
from operating_data import enrich
from operations_exports import expectations, export_operations
from simulation import BRAND, CUTS, Operation, SEED, START, iso


PACKAGE_ROOT = Path(__file__).resolve().parents[1]
PDF_ROOT = PACKAGE_ROOT / "documentos"
SNAPSHOT = "snapshot-2026-11-23T140000Z"
DELTA = "delta-2026-11-23T183000Z"


def json_value(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def metadata_file(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


class Bucket:
    def __init__(self, root):
        self.root = root
        self.files = []

    @staticmethod
    def batch(timestamp):
        if timestamp[:7] < "2026-11":
            return timestamp[:7]
        return SNAPSHOT if timestamp <= CUTS[0] else DELTA

    @staticmethod
    def extracted_at(batch):
        if batch == SNAPSHOT:
            return CUTS[0]
        if batch == DELTA:
            return CUTS[1]
        year, month = map(int, batch.split("-"))
        return iso(date(year, month, monthrange(year, month)[1]), 23, 59, 59)

    def _path(self, source, resource, account, batch, part, extension):
        path = self.root / "raw" / source / resource / account / batch / f"{part}.{extension}"
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            raise ValueError(f"Duplicate extract: {path}")
        return path

    def _record(self, path, source, resource, account, batch, extension, rows, contract):
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        self.files.append(dict(path=path.relative_to(self.root).as_posix(), source=source, resource=resource,
                               account=account, batch=batch, format=extension, rows=rows, bytes=path.stat().st_size,
                               sha256=digest, extracted_at=self.extracted_at(batch), contract=contract))

    def _table(self, extension, delimiter, source, resource, account, batch, rows, part, contract):
        iterator = iter(rows)
        first = next(iterator, None)
        if first is None:
            return
        path = self._path(source, resource, account, batch, part, extension)
        with path.open("w", encoding="utf-8", newline="") as stream:
            out = csv.DictWriter(stream, fieldnames=list(first), delimiter=delimiter, lineterminator="\n")
            out.writeheader()
            out.writerow(first)
            count = 1
            for row in iterator:
                out.writerow(row)
                count += 1
        self._record(path, source, resource, account, batch, extension, count, contract)

    def csv(self, source, resource, account, batch, rows, *, part="data", contract=""):
        self._table("csv", ",", source, resource, account, batch, rows, part, contract)

    def tsv(self, source, resource, account, batch, rows, *, part="data", contract=""):
        self._table("tsv", "\t", source, resource, account, batch, rows, part, contract)

    def jsonl(self, source, resource, account, batch, rows, *, part="data", contract=""):
        path = self._path(source, resource, account, batch, part, "jsonl")
        count = 0
        with path.open("w", encoding="utf-8", newline="\n") as stream:
            for row in rows:
                stream.write(json_value(row) + "\n")
                count += 1
        self._record(path, source, resource, account, batch, "jsonl", count, contract)

    def json(self, source, resource, account, batch, payload, *, rows, part="data", contract=""):
        path = self._path(source, resource, account, batch, part, "json")
        path.write_text(json_value(payload) + "\n", encoding="utf-8", newline="\n")
        self._record(path, source, resource, account, batch, "json", rows, contract)

    def document(self, source, resource, account, batch, part, content, *, contract=""):
        path = self._path(source, resource, account, batch, part, "md")
        path.write_text(content, encoding="utf-8", newline="\n")
        self._record(path, source, resource, account, batch, "md", 1, contract)

    def pdf(self, source, resource, account, batch, part, *, reference, known_at, contract, bill_total_usd_cents=None):
        if known_at > self.extracted_at(batch):
            raise ValueError(f"Document {reference} is not available by {batch}")
        local_pdf = PDF_ROOT / f"{part}.pdf"
        path = self._path(source, resource, account, batch, part, "pdf")
        if local_pdf.is_file():
            content = local_pdf.read_bytes()
        else:
            with ZipFile(PACKAGE_ROOT / "dataset" / "brumaveta-raw.zip") as archive:
                content = archive.read(path.relative_to(self.root).as_posix())
        if not content.startswith(b"%PDF-"):
            raise ValueError(f"Invalid PDF asset: {part}")
        path.write_bytes(content)
        self._record(path, source, resource, account, batch, "pdf", 1, contract)
        self.files[-1].update(document_ref=reference, known_at=known_at)
        if bill_total_usd_cents is not None:
            self.files[-1]["bill_total_usd_cents"] = bill_total_usd_cents

    def manifest(self, fixture, seed):
        manifest = dict(
            dataset="ecommerce-ontology-brumaveta", version=3, synthetic=True, seed=seed,
            brand=BRAND, start_date=str(START), time_zone="UTC", reporting_currency="USD", data_prefix="raw/",
            cuts=dict(before=CUTS[0], after=CUTS[1]), counts=fixture["counts"],
            raw_records=sum(entry["rows"] for entry in self.files),
            files=sorted(self.files, key=lambda entry: entry["path"]),
        )
        metadata_file(self.root / "manifest.json", manifest)
        metadata_file(self.root / "expected.json", fixture)
        return manifest


def build(root, seed):
    world = Operation(seed).run()
    world["seed"] = seed
    enrich(world, seed)
    writer = Bucket(root)
    export_commerce(world, writer)
    export_finance_marketing(world, writer)
    export_operations(world, writer, include_reference_documents=(seed == SEED))
    return writer.manifest(expectations(world), seed)


def archive_bucket(root, destination):
    with ZipFile(destination, "w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(root.rglob("*")):
            if path.is_file():
                info = ZipInfo(path.relative_to(root).as_posix(), date_time=(2026, 11, 23, 0, 0, 0))
                info.compress_type = ZIP_DEFLATED
                info.external_attr = 0o644 << 16
                with path.open("rb") as source, archive.open(info, "w") as output:
                    copyfileobj(source, output)


def main():
    parser = ArgumentParser(description=__doc__)
    destinations = parser.add_mutually_exclusive_group()
    destinations.add_argument("--output", type=Path, default=PACKAGE_ROOT / "dataset" / "brumaveta-raw.zip")
    destinations.add_argument("--directory", type=Path, help="Create an unpacked bucket at a new path")
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--replace", action="store_true", help="Replace an existing ZIP at --output")
    args = parser.parse_args()
    if args.directory:
        args.directory.mkdir(parents=True, exist_ok=False)
        manifest = build(args.directory, args.seed)
        destination = args.directory
    else:
        destination = args.output.resolve()
        if destination.exists() and not args.replace:
            parser.error(f"{destination} exists; use --replace to regenerate")
        destination.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".build-brumaveta-", dir=destination.parent) as tmp:
            root = Path(tmp) / "bucket"
            root.mkdir()
            manifest = build(root, args.seed)
            archive = Path(tmp) / "result.zip"
            archive_bucket(root, archive)
            os.replace(archive, destination)
    print(json.dumps(dict(path=str(destination), records=manifest["raw_records"], files=len(manifest["files"]),
                          counts=manifest["counts"]), ensure_ascii=True))


if __name__ == "__main__":
    main()
