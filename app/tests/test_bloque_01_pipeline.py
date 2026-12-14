from __future__ import annotations

import json
import zipfile
from decimal import Decimal

import duckdb
import pytest

from ecommerce_ontology_core.db import get_conn, run_migrations
from ecommerce_ontology_core.graph_store import (
    GraphEdge,
    GraphNode,
    PostgresAgeGraphStore,
    age_graph_name_for_tenant,
)
from ecommerce_ontology_core.models import CUT_AFTER, CUT_BEFORE, normalize_cut
from ecommerce_ontology_core.settings import get_settings
from ecommerce_ontology_core.storage import REQUIRED_CONTAINERS, get_storage
from ecommerce_ontology_pipeline.bronze import verify_and_ingest_bronze
from ecommerce_ontology_pipeline.gold import build_gold_dbt, get_duckdb_path
from ecommerce_ontology_pipeline.graph_validator import validate_age_graph_in_tx
from ecommerce_ontology_pipeline.ontology import build_and_publish_ontology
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


def test_01_bronze_azurite_and_postgres_age_no_expected_json(pipeline_ready):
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

    # PostgreSQL catalog + Apache AGE validation records exist
    with get_conn(cfg) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT extversion FROM pg_extension WHERE extname = 'age'")
            assert cur.fetchone() is not None
            cur.execute("SELECT COUNT(*) AS c FROM catalog.batches WHERE status = 'verified'")
            assert cur.fetchone()["c"] >= 1
            cur.execute("SELECT COUNT(*) AS c FROM catalog.manifest_files")
            assert cur.fetchone()["c"] == 1641
            cur.execute("SELECT COUNT(*) AS c FROM catalog.published_datasets WHERE layer = 'gold'")
            assert cur.fetchone()["c"] >= 4
            cur.execute("SELECT COUNT(*) AS c FROM ontology.graph_versions WHERE validation_conforms = TRUE")
            assert cur.fetchone()["c"] == 2
            cur.execute("SELECT COUNT(DISTINCT cut_t) AS c FROM ontology.graph_validations WHERE conforms = TRUE")
            assert cur.fetchone()["c"] == 2


def test_02_cut_1400_v001_metrics_and_no_future_leak(pipeline_ready):
    cfg = pipeline_ready["cfg"]
    exp = pipeline_ready["expected"]["cases"]["shared_inventory"]
    con = duckdb.connect(str(get_duckdb_path(cfg)))
    try:
        row = con.execute(
            "SELECT on_hand, committed, available FROM gold_stock_vendible(?) WHERE variant_id = 'V-001' AND pool_id = 'FBA-US'",
            [CUT_BEFORE],
        ).fetchone()
        assert row == (141, 2, exp["available_by_cut"][CUT_BEFORE])
        assert row[2] == 139

        rec = con.execute(
            "SELECT available, reconciled_with_fba_daily FROM gold_stock_vendible_cuts WHERE cut_t = ? AND variant_id = 'V-001' AND pool_id = 'FBA-US'",
            [CUT_BEFORE],
        ).fetchone()
        assert rec == (139, True)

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

        po = con.execute(
            "SELECT quantity, expected_at, status FROM gold_reposicion_abierta(?) WHERE purchase_order_id = 'PO-DEMO-20261116'",
            [CUT_BEFORE],
        ).fetchone()
        assert po == (120, exp["eta_before"], "open")
        assert po[1] == "2026-11-27T10:00:00Z"
    finally:
        con.close()

    # Verify Apache AGE cut 14:00 graph has NO supplier_eta_update.pdf and NO email_supplier_v001_batch_terms.md
    gs = PostgresAgeGraphStore(cfg)
    nodes_14, _ = gs.get_subgraph(cut_t=CUT_BEFORE, role="Finanzas")
    serialized_14 = json.dumps(nodes_14, ensure_ascii=False)
    assert "supplier_eta_update.pdf" not in serialized_14
    assert "email_supplier_v001_batch_terms.md" not in serialized_14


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

    # Verify Apache AGE single tenant graph PROV-O openCypher links at current state (18:30)
    gs = PostgresAgeGraphStore(cfg)
    gname = age_graph_name_for_tenant()
    with get_conn(cfg) as conn:
        rows = gs.run_cypher(
            conn,
            gname,
            """
            MATCH (po:OrdenCompra {node_id: 'PO-DEMO-20261116'})-[r1:REVISION_ACTUAL]->(rev:RevisionETA)-[r2:WAS_DERIVED_FROM]->(ev)
            WHERE po.is_current = true AND r1.is_current = true AND rev.is_current = true AND r2.is_current = true AND ev.is_current = true
            RETURN rev.llegadaPrevista, ev.rutaFuente, ev.localizador
            """,
            ["eta", "src", "loc"],
        )
    assert len(rows) == 3
    assert all(normalize_cut(str(r["eta"])) == "2026-12-03T10:00:00Z" for r in rows)
    sources_locs = {(str(r["src"]), str(r["loc"])) for r in rows}
    assert ("raw/operations/purchase_orders/us/delta-2026-11-23T183000Z/data.csv", "row:2") in sources_locs
    assert ("raw/operations/documents/global/delta-2026-11-23T183000Z/supplier_eta_update.pdf", "page:1") in sources_locs
    assert ("raw/operations/documents/global/delta-2026-11-23T183000Z/email_supplier_v001_batch_terms.md", "section:body") in sources_locs


def test_04_immutability_and_idempotency(pipeline_ready):
    cfg = pipeline_ready["cfg"]
    store = pipeline_ready["store"]

    b2 = verify_and_ingest_bronze(cfg, store)
    s2 = build_silver_block1(cfg, store)
    g2 = build_gold_dbt(cfg, store)
    o2 = build_and_publish_ontology(cfg, store)

    assert b2.files_verified == pipeline_ready["bronze"].files_verified
    assert s2.tables_written == pipeline_ready["silver"].tables_written
    assert g2.gold_tables == pipeline_ready["gold"].gold_tables
    assert o2.cuts_published == pipeline_ready["ontology"].cuts_published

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


def test_05_negative_postgres_validator_blocks_invalid_revisions_with_rollback():
    cfg = get_settings()
    gs = PostgresAgeGraphStore(cfg)

    # Case A: RevisionETA missing WAS_DERIVED_FROM MUST fail & ROLLBACK cleanly
    g_a = "brumaveta_neg_test_a"
    with get_conn(cfg) as conn:
        gs.replace_cut_graph_in_tx(
            conn,
            CUT_AFTER,
            [
                GraphNode("PO-BAD-1", "OrdenCompra", {"cantidadOrdenada": 100}, ["Finanzas", "Compras"]),
                GraphNode("var-V-001", "Variante", {"codigoSKU": "BRV-001"}, ["Finanzas", "Compras"]),
                GraphNode("grupo-FBA-US", "GrupoStock", {"pool_id": "FBA-US"}, ["Finanzas", "Compras"]),
                GraphNode("rev-bad-1", "RevisionETA", {"llegadaPrevista": "2026-12-03T10:00:00Z", "fechaConocimiento": "2026-11-23T16:00:00Z"}, ["Finanzas", "Compras"]),
            ],
            [
                GraphEdge("PO-BAD-1", "var-V-001", "REPONE_VARIANTE", "reponeVariante", {}, ["Finanzas", "Compras"]),
                GraphEdge("PO-BAD-1", "grupo-FBA-US", "DESTINO_GRUPO_STOCK", "destinoGrupoStock", {}, ["Finanzas", "Compras"]),
                GraphEdge("PO-BAD-1", "rev-bad-1", "REVISION_ACTUAL", "revisionActual", {}, ["Finanzas", "Compras"]),
            ],
            graph_name=g_a,
        )
        res_a = validate_age_graph_in_tx(conn, g_a, CUT_AFTER, gs)
        assert res_a.conforms is False
        assert any(v["rule"] == "mandatory_prov_evidence" for v in res_a.violations)
        conn.rollback()

    with get_conn(cfg) as conn:
        assert gs.graph_exists(conn, g_a) is False

    # Case B: OrdenCompra with TWO active RevisionETAs MUST fail & ROLLBACK cleanly
    g_b = "brumaveta_neg_test_b"
    with get_conn(cfg) as conn:
        gs.replace_cut_graph_in_tx(
            conn,
            CUT_AFTER,
            [
                GraphNode("PO-BAD-2", "OrdenCompra", {"cantidadOrdenada": 100}, ["Finanzas", "Compras"]),
                GraphNode("var-V-001", "Variante", {"codigoSKU": "BRV-001"}, ["Finanzas", "Compras"]),
                GraphNode("grupo-FBA-US", "GrupoStock", {"pool_id": "FBA-US"}, ["Finanzas", "Compras"]),
                GraphNode("rev-bad-2a", "RevisionETA", {"llegadaPrevista": "2026-11-27T10:00:00Z", "fechaConocimiento": "2026-11-23T14:00:00Z"}, ["Finanzas", "Compras"]),
                GraphNode("rev-bad-2b", "RevisionETA", {"llegadaPrevista": "2026-12-03T10:00:00Z", "fechaConocimiento": "2026-11-23T16:00:00Z"}, ["Finanzas", "Compras"]),
            ],
            [
                GraphEdge("PO-BAD-2", "var-V-001", "REPONE_VARIANTE", "reponeVariante", {}, ["Finanzas", "Compras"]),
                GraphEdge("PO-BAD-2", "grupo-FBA-US", "DESTINO_GRUPO_STOCK", "destinoGrupoStock", {}, ["Finanzas", "Compras"]),
                GraphEdge("PO-BAD-2", "rev-bad-2a", "REVISION_ACTUAL", "revisionActual", {}, ["Finanzas", "Compras"]),
                GraphEdge("PO-BAD-2", "rev-bad-2b", "REVISION_ACTUAL", "revisionActual", {}, ["Finanzas", "Compras"]),
            ],
            graph_name=g_b,
        )
        res_b = validate_age_graph_in_tx(conn, g_b, CUT_AFTER, gs)
        assert res_b.conforms is False
        assert any(v["rule"] == "orden_compra_single_revision_eta" for v in res_b.violations)
        conn.rollback()

    with get_conn(cfg) as conn:
        assert gs.graph_exists(conn, g_b) is False


def test_06_sql_age_cypher_consistency_and_zero_rate_guard(pipeline_ready):
    cfg = pipeline_ready["cfg"]
    gs = PostgresAgeGraphStore(cfg)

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

            gname = age_graph_name_for_tenant()
            with get_conn(cfg) as pg:
                age_eta = gs.run_cypher(
                    pg,
                    gname,
                    f"""
                    MATCH (po:OrdenCompra {{node_id: 'PO-DEMO-20261116'}})-[r:REVISION_ACTUAL]->(rev:RevisionETA)
                    WHERE r.valid_from <= '{cut_t}' AND (r.valid_to IS NULL OR r.valid_to > '{cut_t}')
                      AND rev.valid_from <= '{cut_t}' AND (rev.valid_to IS NULL OR rev.valid_to > '{cut_t}')
                    RETURN rev.llegadaPrevista
                    """,
                    ["eta"],
                )
                age_avail = gs.run_cypher(
                    pg,
                    gname,
                    f"""
                    MATCH (obs:ObservacionStock)-[r1:OBSERVA_VARIANTE]->(:Variante {{node_id: 'var-V-001'}}),
                          (obs)-[r2:OBSERVA_GRUPO_STOCK]->(:GrupoStock {{node_id: 'grupo-FBA-US'}})
                    WHERE obs.valid_from <= '{cut_t}' AND (obs.valid_to IS NULL OR obs.valid_to > '{cut_t}')
                      AND r1.valid_from <= '{cut_t}' AND (r1.valid_to IS NULL OR r1.valid_to > '{cut_t}')
                      AND r2.valid_from <= '{cut_t}' AND (r2.valid_to IS NULL OR r2.valid_to > '{cut_t}')
                    RETURN obs.stockVendible
                    """,
                    ["avail"],
                )
            assert len(age_eta) == 1
            assert normalize_cut(str(age_eta[0]["eta"])) == sql_eta
            assert len(age_avail) == 1
            assert int(age_avail[0]["avail"]) == sql_avail

        zero_row = con.execute(
            "SELECT coverage_days, coverage_status FROM gold_cobertura_dias(?) WHERE shipments_7d_total = 0 LIMIT 1",
            [CUT_BEFORE],
        ).fetchone()
        assert zero_row == (None, "sin ritmo observable")
    finally:
        con.close()
