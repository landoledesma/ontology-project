from __future__ import annotations

import json
import zipfile
from decimal import Decimal

import duckdb
import pytest
from rdflib import Dataset, Graph, Literal, Namespace, URIRef
from rdflib.namespace import PROV, RDF, XSD

from ecommerce_ontology_core.db import get_conn, run_migrations
from ecommerce_ontology_core.models import CUT_AFTER, CUT_BEFORE, GRAPH_URI_PREFIX, ONTOLOGY_URI_PREFIX, cut_graph_uri, normalize_cut
from ecommerce_ontology_core.settings import get_settings
from ecommerce_ontology_core.storage import REQUIRED_CONTAINERS, get_storage
from ecommerce_ontology_pipeline.bronze import verify_and_ingest_bronze
from ecommerce_ontology_pipeline.gold import build_gold_dbt, get_duckdb_path
from ecommerce_ontology_pipeline.ontology import (
    BV,
    EO,
    build_and_publish_ontology,
    validate_graph_shacl,
)
from ecommerce_ontology_pipeline.silver import build_silver_block1


def _load_expected() -> dict:
    """Strictly test-only reader for expected.json directly from dataset zip."""
    cfg = get_settings()
    with zipfile.ZipFile(cfg.resolve_dataset_zip(), "r") as zf:
        return json.loads(zf.read("expected.json").decode("utf-8"))


@pytest.fixture(scope="module")
def pipeline_ready():
    cfg = get_settings()
    store = get_storage(cfg)
    run_migrations(cfg)
    bronze = verify_and_ingest_bronze(cfg, store)
    silver = build_silver_block1(cfg, store)
    gold = build_gold_dbt(cfg, store)
    ont = build_and_publish_ontology(cfg, store)
    return {
        "cfg": cfg,
        "store": store,
        "bronze": bronze,
        "silver": silver,
        "gold": gold,
        "ontology": ont,
        "expected": _load_expected(),
    }


def test_01_bronze_azurite_and_postgres_no_expected_json(pipeline_ready):
    cfg = pipeline_ready["cfg"]
    store = pipeline_ready["store"]
    bronze = pipeline_ready["bronze"]

    assert bronze.files_verified == 1641
    assert bronze.expected_json_excluded is True

    # Zero expected.json in ANY container
    for container in REQUIRED_CONTAINERS:
        paths = store.list_paths(container)
        assert all("expected.json" not in p.lower() for p in paths)

    # StoragePort must actively block expected.json
    with pytest.raises(PermissionError):
        store.write_bytes("bronze", "expected.json", b"{}")
    with pytest.raises(PermissionError):
        store.read_raw("expected.json")

    # PostgreSQL catalog records exist
    with get_conn(cfg) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM catalog.batches WHERE status = 'verified'")
            assert cur.fetchone()["c"] >= 1
            cur.execute("SELECT COUNT(*) AS c FROM catalog.manifest_files")
            assert cur.fetchone()["c"] == 1641
            cur.execute("SELECT COUNT(*) AS c FROM catalog.published_datasets WHERE layer = 'gold'")
            assert cur.fetchone()["c"] >= 4
            cur.execute("SELECT COUNT(*) AS c FROM ontology.graph_versions WHERE shacl_conforms = TRUE")
            assert cur.fetchone()["c"] == 2


def test_02_cut_1400_v001_metrics_and_no_future_leak(pipeline_ready):
    cfg = pipeline_ready["cfg"]
    exp = pipeline_ready["expected"]["cases"]["shared_inventory"]
    con = duckdb.connect(str(get_duckdb_path(cfg)))
    try:
        # Parameterized DuckDB macro gold_stock_vendible(T)
        row = con.execute(
            "SELECT on_hand, committed, available FROM gold_stock_vendible(?) WHERE variant_id = 'V-001' AND pool_id = 'FBA-US'",
            [CUT_BEFORE],
        ).fetchone()
        assert row == (141, 2, exp["available_by_cut"][CUT_BEFORE])
        assert row[2] == 139

        # Reconciled with fba_inventory_daily in dbt gold table
        rec = con.execute(
            "SELECT available, reconciled_with_fba_daily FROM gold_stock_vendible_cuts WHERE cut_t = ? AND variant_id = 'V-001' AND pool_id = 'FBA-US'",
            [CUT_BEFORE],
        ).fetchone()
        assert rec == (139, True)

        # Parameterized DuckDB macro gold_cobertura_dias(T)
        cov = con.execute(
            """
            SELECT available, shipments_7d_amz_us, shipments_7d_amz_mx, shipments_7d_total,
                   daily_rate_7d, coverage_days, coverage_status
            FROM gold_cobertura_dias(?)
            WHERE variant_id = 'V-001' AND pool_id = 'FBA-US'
            """,
            [CUT_BEFORE],
        ).fetchone()
        assert cov[0] == 139
        assert cov[1] == 21
        assert cov[2] == 26
        assert cov[3] == 47
        assert abs(cov[4] - (47 / 7.0)) < 1e-9
        assert Decimal(f"{cov[5]:.2f}") == Decimal("20.70")
        assert cov[6] == "ok"

        # Parameterized DuckDB macro gold_reposicion_abierta(T)
        po = con.execute(
            "SELECT quantity, expected_at, status FROM gold_reposicion_abierta(?) WHERE purchase_order_id = 'PO-DEMO-20261116'",
            [CUT_BEFORE],
        ).fetchone()
        assert po == (120, exp["eta_before"], "open")
        assert po[1] == "2026-11-27T10:00:00Z"
    finally:
        con.close()

    # Verify TriG cut 14:00 graph has NO supplier_eta_update.pdf and NO email_supplier_v001_batch_terms.md
    ds = Dataset()
    ds.parse(data=pipeline_ready["store"].read_bytes("gold", "ontology/brumaveta.trig").decode("utf-8"), format="trig")
    g_1400 = ds.graph(URIRef(cut_graph_uri(CUT_BEFORE)))
    serialized_1400 = g_1400.serialize(format="turtle")
    assert "supplier_eta_update.pdf" not in serialized_1400
    assert "email_supplier_v001_batch_terms.md" not in serialized_1400


def test_03_cut_1830_v001_metrics_and_provo_citations(pipeline_ready):
    cfg = pipeline_ready["cfg"]
    exp = pipeline_ready["expected"]["cases"]["shared_inventory"]
    con = duckdb.connect(str(get_duckdb_path(cfg)))
    try:
        row = con.execute(
            "SELECT on_hand, committed, available FROM gold_stock_vendible(?) WHERE variant_id = 'V-001' AND pool_id = 'FBA-US'",
            [CUT_AFTER],
        ).fetchone()
        assert row == (141, 4, exp["available_by_cut"][CUT_AFTER])
        assert row[2] == 137

        cov = con.execute(
            "SELECT available, shipments_7d_total, coverage_days, coverage_status FROM gold_cobertura_dias(?) WHERE variant_id = 'V-001' AND pool_id = 'FBA-US'",
            [CUT_AFTER],
        ).fetchone()
        assert cov[0] == 137
        assert cov[1] == 47
        assert Decimal(f"{cov[2]:.2f}") == Decimal("20.40")
        assert cov[3] == "ok"

        po = con.execute(
            "SELECT quantity, expected_at, status, source_path, source_row FROM gold_reposicion_abierta(?) WHERE purchase_order_id = 'PO-DEMO-20261116'",
            [CUT_AFTER],
        ).fetchone()
        assert po[0] == 120
        assert po[1] == exp["eta_after"]
        assert po[1] == "2026-12-03T10:00:00Z"
        assert po[2] == "eta_updated"
        assert po[3] == "raw/operations/purchase_orders/us/delta-2026-11-23T183000Z/data.csv"
        assert po[4] == 2
    finally:
        con.close()

    # Verify TriG cut 18:30 PROV-O links to CSV row 2, supplier_eta_update.pdf page 1, and email_supplier_v001_batch_terms.md
    ds = Dataset()
    ds.parse(data=pipeline_ready["store"].read_bytes("gold", "ontology/brumaveta.trig").decode("utf-8"), format="trig")
    g_1830 = ds.graph(URIRef(cut_graph_uri(CUT_AFTER)))
    q = f"""
    PREFIX eo: <{ONTOLOGY_URI_PREFIX}>
    PREFIX bv: <{GRAPH_URI_PREFIX}>
    PREFIX prov: <http://www.w3.org/ns/prov#>
    SELECT ?eta ?src ?loc WHERE {{
        bv:PO-DEMO-20261116 eo:revisionActual ?rev .
        ?rev eo:llegadaPrevista ?eta ;
             prov:wasDerivedFrom ?ev .
        ?ev eo:rutaFuente ?src ;
            eo:localizador ?loc .
    }}
    """
    rows = [(normalize_cut(str(r.eta)), str(r.src), str(r.loc)) for r in g_1830.query(q)]
    assert len(rows) == 3
    assert all(r[0] == "2026-12-03T10:00:00Z" for r in rows)
    sources_locs = {(r[1], r[2]) for r in rows}
    assert ("raw/operations/purchase_orders/us/delta-2026-11-23T183000Z/data.csv", "row:2") in sources_locs
    assert ("raw/operations/documents/global/delta-2026-11-23T183000Z/supplier_eta_update.pdf", "page:1") in sources_locs
    assert ("raw/operations/documents/global/delta-2026-11-23T183000Z/email_supplier_v001_batch_terms.md", "section:body") in sources_locs


def test_04_immutability_and_idempotency(pipeline_ready):
    cfg = pipeline_ready["cfg"]
    store = pipeline_ready["store"]

    # Re-run bronze + silver + gold + ontology
    b2 = verify_and_ingest_bronze(cfg, store)
    s2 = build_silver_block1(cfg, store)
    g2 = build_gold_dbt(cfg, store)
    o2 = build_and_publish_ontology(cfg, store)

    assert b2.files_verified == pipeline_ready["bronze"].files_verified
    assert s2.tables_written == pipeline_ready["silver"].tables_written
    assert g2.gold_tables == pipeline_ready["gold"].gold_tables
    assert o2.cuts_published == pipeline_ready["ontology"].cuts_published

    # Cut 14:00 must remain 100% immutable
    con = duckdb.connect(str(get_duckdb_path(cfg)))
    try:
        v14 = con.execute(
            "SELECT available, coverage_days FROM gold_cobertura_dias(?) WHERE variant_id = 'V-001' AND pool_id = 'FBA-US'",
            [CUT_BEFORE],
        ).fetchone()
        assert v14[0] == 139
        assert Decimal(f"{v14[1]:.2f}") == Decimal("20.70")
    finally:
        con.close()


def test_05_negative_shacl_blocks_invalid_revisions():
    # Case A: RevisionETA missing prov:wasDerivedFrom MUST fail SHACL
    g_no_prov = Graph()
    g_no_prov.add((BV["PO-BAD-1"], RDF.type, EO.OrdenCompra))
    g_no_prov.add((BV["PO-BAD-1"], EO.reponeVariante, BV["var-V-001"]))
    g_no_prov.add((BV["PO-BAD-1"], EO.destinoGrupoStock, BV["grupo-FBA-US"]))
    g_no_prov.add((BV["PO-BAD-1"], EO.revisionActual, BV["rev-bad-1"]))
    g_no_prov.add((BV["rev-bad-1"], RDF.type, EO.RevisionETA))
    g_no_prov.add((BV["rev-bad-1"], EO.llegadaPrevista, Literal("2026-12-03T10:00:00Z", datatype=XSD.dateTime)))
    g_no_prov.add((BV["rev-bad-1"], EO.fechaConocimiento, Literal("2026-11-23T16:00:00Z", datatype=XSD.dateTime)))

    conforms_a, report_a = validate_graph_shacl(g_no_prov)
    assert conforms_a is False
    assert "wasDerivedFrom" in report_a or "Evidencia" in report_a

    # Case B: RevisionETA with TWO llegadaPrevista dates MUST fail SHACL
    g_two_etas = Graph()
    g_two_etas.add((BV["PO-BAD-2"], RDF.type, EO.OrdenCompra))
    g_two_etas.add((BV["PO-BAD-2"], EO.reponeVariante, BV["var-V-001"]))
    g_two_etas.add((BV["PO-BAD-2"], EO.destinoGrupoStock, BV["grupo-FBA-US"]))
    g_two_etas.add((BV["PO-BAD-2"], EO.revisionActual, BV["rev-bad-2"]))
    g_two_etas.add((BV["rev-bad-2"], RDF.type, EO.RevisionETA))
    g_two_etas.add((BV["rev-bad-2"], EO.llegadaPrevista, Literal("2026-11-27T10:00:00Z", datatype=XSD.dateTime)))
    g_two_etas.add((BV["rev-bad-2"], EO.llegadaPrevista, Literal("2026-12-03T10:00:00Z", datatype=XSD.dateTime)))
    g_two_etas.add((BV["rev-bad-2"], EO.fechaConocimiento, Literal("2026-11-23T16:00:00Z", datatype=XSD.dateTime)))
    g_two_etas.add((BV["rev-bad-2"], PROV.wasDerivedFrom, BV["ev-bad-2"]))
    g_two_etas.add((BV["ev-bad-2"], RDF.type, EO.Evidencia))
    g_two_etas.add((BV["ev-bad-2"], EO.rutaFuente, Literal("test.csv", datatype=XSD.string)))
    g_two_etas.add((BV["ev-bad-2"], EO.localizador, Literal("row:2", datatype=XSD.string)))
    g_two_etas.add((BV["ev-bad-2"], EO.fechaConocimiento, Literal("2026-11-23T16:00:00Z", datatype=XSD.dateTime)))

    conforms_b, report_b = validate_graph_shacl(g_two_etas)
    assert conforms_b is False
    assert "llegadaPrevista" in report_b


def test_06_sql_sparql_consistency_and_zero_rate_guard(pipeline_ready):
    cfg = pipeline_ready["cfg"]
    store = pipeline_ready["store"]
    ds = Dataset()
    ds.parse(data=store.read_bytes("gold", "ontology/brumaveta.trig").decode("utf-8"), format="trig")

    con = duckdb.connect(str(get_duckdb_path(cfg)))
    try:
        for cut_t in (CUT_BEFORE, CUT_AFTER):
            sql_eta = con.execute(
                "SELECT expected_at FROM gold_reposicion_abierta(?) WHERE purchase_order_id = 'PO-DEMO-20261116'",
                [cut_t],
            ).fetchone()[0]
            sql_avail = con.execute(
                "SELECT available FROM gold_stock_vendible(?) WHERE variant_id = 'V-001' AND pool_id = 'FBA-US'",
                [cut_t],
            ).fetchone()[0]

            g = ds.graph(URIRef(cut_graph_uri(cut_t)))
            sparql_eta = list(
                g.query(
                    f"""
                    PREFIX eo: <{ONTOLOGY_URI_PREFIX}>
                    PREFIX bv: <{GRAPH_URI_PREFIX}>
                    SELECT ?eta WHERE {{
                        bv:PO-DEMO-20261116 eo:revisionActual/eo:llegadaPrevista ?eta .
                    }}
                    """
                )
            )
            sparql_avail = list(
                g.query(
                    f"""
                    PREFIX eo: <{ONTOLOGY_URI_PREFIX}>
                    PREFIX bv: <{GRAPH_URI_PREFIX}>
                    SELECT ?avail WHERE {{
                        ?obs a eo:ObservacionStock ;
                             eo:observaVariante bv:var-V-001 ;
                             eo:observaGrupoStock bv:grupo-FBA-US ;
                             eo:stockVendible ?avail .
                    }}
                    """
                )
            )
            assert len(sparql_eta) == 1
            assert normalize_cut(str(sparql_eta[0].eta)) == sql_eta
            assert len(sparql_avail) == 1
            assert int(sparql_avail[0].avail) == sql_avail

        # Zero-rate coverage guard (e.g., 3PL-US has no FBA shipments -> coverage_status = 'sin ritmo observable')
        zero_row = con.execute(
            "SELECT coverage_days, coverage_status FROM gold_cobertura_dias(?) WHERE shipments_7d_total = 0 LIMIT 1",
            [CUT_BEFORE],
        ).fetchone()
        assert zero_row == (None, "sin ritmo observable")
    finally:
        con.close()
