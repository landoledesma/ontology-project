from __future__ import annotations

import json

import pytest

from ecommerce_ontology_api.graph_view import build_instances_graph
from ecommerce_ontology_core.db import get_conn
from ecommerce_ontology_core.graph_store import (
    GraphEdge,
    GraphNode,
    PostgresAgeGraphStore,
    age_graph_name_for_tenant,
)
from ecommerce_ontology_core.models import CUT_AFTER, CUT_BEFORE, DEFAULT_STORE_ID
from ecommerce_ontology_core.settings import get_settings
from ecommerce_ontology_core.storage import get_storage
from ecommerce_ontology_pipeline.graph_validator import validate_age_graph_in_tx
from ecommerce_ontology_worker.agent import run_analyst
from ecommerce_ontology_worker.policy import AccessDeniedError, AccessGateContext
from ecommerce_ontology_worker.tools import (
    execute_evidence_lookup,
    execute_evidence_search,
    execute_gold_sql,
    execute_graph_search,
    execute_graph_traverse,
    execute_scenario_simulation,
)


def test_01_single_tenant_graph_no_legacy_cut_graphs_and_deduplicated_evidence():
    cfg = get_settings()
    gs = PostgresAgeGraphStore(cfg)
    tenant_graph = age_graph_name_for_tenant(DEFAULT_STORE_ID)
    assert tenant_graph == "tenant_taller_brumaveta"

    with get_conn(cfg) as conn:
        graphs = gs.list_graphs(conn)
        # Exactly 1 production AGE graph for the tenant, zero legacy per-cut graphs
        assert tenant_graph in graphs
        assert not any(g.startswith("brumaveta_corte_") for g in graphs)
        assert graphs == [tenant_graph]

        with conn.cursor() as cur:
            # Zero legacy -corte- duplicated rows in ontology.evidence_index
            cur.execute("SELECT COUNT(*) AS c FROM ontology.evidence_index WHERE evidence_id LIKE '%%-corte-%%'")
            assert cur.fetchone()["c"] == 0

            # Stable documents exist EXACTLY ONCE (not duplicated per cut)
            for doc_suffix in (
                "promotion_policy.md",
                "3pl_rate_card.md",
                "return_and_refund_policy.md",
                "shipping_sla_policy.md",
                "invoice_meta_ads.pdf",
                "supplier_split_delivery.pdf",
                "supplier_eta_update.pdf",
                "email_supplier_v001_batch_terms.md",
            ):
                cur.execute(
                    "SELECT COUNT(*) AS c FROM ontology.evidence_index WHERE store_id = %s AND source_path LIKE %s",
                    (DEFAULT_STORE_ID, f"%/{doc_suffix}"),
                )
                assert cur.fetchone()["c"] == 1, f"Expected exactly 1 evidence_index row for {doc_suffix}"


def test_02_scd2_zero_duplication_and_proper_version_closing_across_batches():
    cfg = get_settings()
    gs = PostgresAgeGraphStore(cfg)
    gname = age_graph_name_for_tenant(DEFAULT_STORE_ID)

    with get_conn(cfg) as conn:
        # Stable entities MUST exist only ONCE physically (zero duplication across 14:00 and 18:30 batches!)
        for label, nid in (
            ("Producto", "prod-P-01"),
            ("Variante", "var-V-001"),
            ("Ruta", "ruta-AMZ-US"),
            ("GrupoStock", "grupo-FBA-US"),
            ("OrdenCompra", "PO-DEMO-20261116"),
            ("Tarifario3PL", "tarifario-3PL-US"),
            ("PoliticaComercial", "politica-comercial-base"),
        ):
            rows = gs.run_cypher(
                conn,
                gname,
                f"MATCH (n:{label} {{node_id: '{nid}'}}) RETURN n",
                ["n"],
            )
            assert len(rows) == 1, f"Stable node {label}:{nid} duplicated ({len(rows)} vertices)"
            props = rows[0]["n"]["properties"]
            assert props["is_current"] is True
            assert props["valid_from"] == CUT_BEFORE
            assert props.get("valid_to") is None

        # Mutable ObservacionStock for V-001 FBA-US: 2 SCD2 versions (139 closed @ 18:30, 137 current)
        obs_rows = gs.run_cypher(
            conn,
            gname,
            "MATCH (n:ObservacionStock {node_id: 'obs-stock-V-001-FBA-US'}) RETURN n",
            ["n"],
        )
        assert len(obs_rows) == 2
        obs_by_current = {bool(r["n"]["properties"]["is_current"]): r["n"]["properties"] for r in obs_rows}
        assert obs_by_current[False]["stockVendible"] == 139
        assert obs_by_current[False]["valid_from"] == CUT_BEFORE
        assert obs_by_current[False]["valid_to"] == CUT_AFTER
        assert obs_by_current[True]["stockVendible"] == 137
        assert obs_by_current[True]["valid_from"] == CUT_AFTER
        assert obs_by_current[True].get("valid_to") is None

        # Mutable RevisionETA on PO-DEMO-20261116: 1 closed REVISION_ACTUAL (27 nov) + 1 current REVISION_ACTUAL (3 dic)
        rev_rows = gs.run_cypher(
            conn,
            gname,
            "MATCH (:OrdenCompra {node_id: 'PO-DEMO-20261116'})-[r:REVISION_ACTUAL]->(rev:RevisionETA) RETURN r, rev",
            ["r", "rev"],
        )
        assert len(rev_rows) == 2
        revs_by_current = {bool(x["r"]["properties"]["is_current"]): x for x in rev_rows}
        assert revs_by_current[False]["r"]["properties"]["valid_to"] == CUT_AFTER
        assert revs_by_current[False]["rev"]["properties"]["is_current"] is False
        assert revs_by_current[False]["rev"]["properties"]["llegadaPrevista"] == "2026-11-27T10:00:00Z"
        assert revs_by_current[True]["r"]["properties"].get("valid_to") is None
        assert revs_by_current[True]["rev"]["properties"]["is_current"] is True
        assert revs_by_current[True]["rev"]["properties"]["llegadaPrevista"] == "2026-12-03T10:00:00Z"

        # Mutable FacturaProveedor bill-BILL-00712: balance 93720 closed @ 18:30 -> balance 0 current
        bill_rows = gs.run_cypher(
            conn,
            gname,
            "MATCH (b:FacturaProveedor {node_id: 'bill-BILL-00712'}) RETURN b",
            ["b"],
        )
        assert len(bill_rows) == 2
        bills_by_cur = {bool(r["b"]["properties"]["is_current"]): r["b"]["properties"] for r in bill_rows}
        assert bills_by_cur[False]["saldoUsdCents"] == 93720
        assert bills_by_cur[False]["valid_to"] == CUT_AFTER
        assert bills_by_cur[True]["saldoUsdCents"] == 0
        assert bills_by_cur[True].get("valid_to") is None


def test_03_zero_temporal_leak_at_1400_on_same_single_graph_and_default_current_mode():
    cfg = get_settings()
    store = get_storage(cfg)
    gs = PostgresAgeGraphStore(cfg)

    # 1. Time-travel as_of=14:00 on the SAME single graph containing 18:30 MUST have zero leaks
    trav_14 = gs.traverse(as_of=CUT_BEFORE, role="Compras", node_id="PO-DEMO-20261116", max_hops=2)
    assert trav_14["graph_name"] == "tenant_taller_brumaveta"
    txt_14 = json.dumps(trav_14, ensure_ascii=False)
    assert "2026-11-27T10:00:00Z" in txt_14
    assert "2026-12-03T10:00:00Z" not in txt_14
    assert "supplier_eta_update.pdf" not in txt_14
    assert "email_supplier_v001_batch_terms.md" not in txt_14

    ref_14 = gs.search_nodes(as_of=CUT_BEFORE, role="Finanzas", query="81000004668", label="Reembolso")
    assert ref_14 == []

    # Evidence search & lookup at 14:00 blocks 16:00 supplier notice even though both live in the same index
    ctx_14 = AccessGateContext(
        store_id=DEFAULT_STORE_ID,
        user_id="demo-compras",
        role="Compras",
        cut_t=CUT_BEFORE,
        mode="ontologia",
        use_current_state=False,
    )
    ev_search_14 = execute_evidence_search(ctx_14, cfg, query="supplier_eta_update MOQ")
    assert all("supplier_eta_update" not in e["source_path"] for e in ev_search_14["evidences"])
    with pytest.raises(AccessDeniedError):
        execute_evidence_lookup(ctx_14, cfg, store, "ev-supplier-eta-update-p1")

    # 2. Default operational mode (as_of=None / cut_t=None) queries current state (is_current=true)
    trav_now = gs.traverse(as_of=None, role="Compras", node_id="PO-DEMO-20261116", max_hops=2)
    assert trav_now["graph_name"] == "tenant_taller_brumaveta"
    txt_now = json.dumps(trav_now, ensure_ascii=False)
    assert "2026-12-03T10:00:00Z" in txt_now
    assert "supplier_eta_update.pdf" in txt_now

    res_now, _ = run_analyst(
        question="¿Cuál es el stock vendible de V-001 en FBA-US y la ETA vigente de PO-DEMO-20261116?",
        role="Compras",
        cut_t=None,
        mode="ontologia",
    )
    assert res_now.status == "ok"
    assert res_now.cut_t == CUT_AFTER
    assert res_now.metrics["cobertura_dias"]["available"] == 137
    assert res_now.metrics["reposicion_abierta"]["expected_at"] == "2026-12-03T10:00:00Z"

    # Visual graph explorer defaults to current state and exposes SCD2 closed+opened versions in delta scope
    delta_view = build_instances_graph(cfg, store, as_of=None, role="Finanzas", scope="delta")
    assert delta_view["graph_name"] == "tenant_taller_brumaveta"
    assert delta_view["mode_temporal"] == "current"
    assert delta_view["stats"]["delta_new_nodes"] >= 5
    assert delta_view["stats"]["delta_closed_nodes"] >= 3


def test_04_third_incremental_batch_keeps_single_graph_and_atomic_rollback_on_corrupt_batch():
    cfg = get_settings()
    gs = PostgresAgeGraphStore(cfg)
    gname = age_graph_name_for_tenant(DEFAULT_STORE_ID)
    t3 = "2026-11-24T10:00:00Z"

    # 1. Apply a synthetic 3rd incremental batch in a transaction, verify SCD2 across 3 timestamps, then rollback cleanly
    with get_conn(cfg) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO ontology.evidence_index (
                    evidence_id, store_id, cut_t, container, path, source_path,
                    locator_type, row_number, known_at, extracted_at,
                    valid_from, valid_to, is_current, allowed_roles, summary
                )
                VALUES (
                    'ev-synth-po-batch3', %s, %s, 'evidencia', 'rows/ev-synth-po-batch3.json',
                    'raw/operations/purchase_orders/us/delta-2026-11-24T100000Z/data.csv',
                    'csv_row', 2, %s, %s, %s, NULL, TRUE, ARRAY['Finanzas', 'Compras'],
                    'Lote 3 sintetico: PO-DEMO-20261116 reprogramada a 2026-12-05T10:00:00Z.'
                )
                """,
                (DEFAULT_STORE_ID, t3, t3, t3, t3),
            )

        stats = gs.apply_batch_scd2_in_tx(
            conn,
            store_id=DEFAULT_STORE_ID,
            batch_as_of=t3,
            nodes=[
                GraphNode(
                    "obs-stock-V-001-FBA-US",
                    "ObservacionStock",
                    {
                        "variant_id": "V-001",
                        "pool_id": "FBA-US",
                        "stockFisico": 134,
                        "stockReservado": 4,
                        "stockVendible": 130,
                        "despachos7d": 49,
                        "estadoCobertura": "ok",
                        "coberturaDias": 18.57,
                        "fechaExtraccion": t3,
                    },
                    allowed_roles=["Finanzas", "Compras"],
                ),
                GraphNode(
                    "rev-PO-DEMO-20261116-20261124T1000Z",
                    "RevisionETA",
                    {
                        "purchase_order_id": "PO-DEMO-20261116",
                        "llegadaPrevista": "2026-12-05T10:00:00Z",
                        "estadoOrden": "eta_updated",
                        "fechaConocimiento": t3,
                        "fechaExtraccion": t3,
                    },
                    allowed_roles=["Finanzas", "Compras"],
                ),
                GraphNode(
                    "ev-synth-po-batch3",
                    "Evidencia",
                    {
                        "rutaFuente": "raw/operations/purchase_orders/us/delta-2026-11-24T100000Z/data.csv",
                        "localizador": "row:2",
                        "fechaConocimiento": t3,
                        "fechaExtraccion": t3,
                    },
                    allowed_roles=["Finanzas", "Compras"],
                ),
            ],
            edges=[
                GraphEdge(
                    "PO-DEMO-20261116",
                    "rev-PO-DEMO-20261116-20261124T1000Z",
                    "REVISION_ACTUAL",
                    "revisionActual",
                    {},
                    allowed_roles=["Finanzas", "Compras"],
                ),
                GraphEdge(
                    "rev-PO-DEMO-20261116-20261124T1000Z",
                    "ev-synth-po-batch3",
                    "WAS_DERIVED_FROM",
                    "prov:wasDerivedFrom",
                    {},
                    allowed_roles=["Finanzas", "Compras"],
                ),
            ],
            graph_name=gname,
            full_snapshot=False,
        )

        # Still EXACTLY 1 AGE graph in Postgres after 3 batches!
        assert gs.list_graphs(conn) == [gname]
        assert stats["nodes_versioned"] == 1
        assert stats["nodes_inserted"] == 2
        assert stats["nodes_closed"] == 1  # previous RevisionETA displaced

        # Blocking validator passes for batch 3 on the single graph
        val3 = validate_age_graph_in_tx(conn, gname, t3, gs, store_id=DEFAULT_STORE_ID)
        assert val3.conforms is True, val3.report_text

        # Stable var-V-001 STILL has exactly 1 vertex; obs-stock-V-001-FBA-US now has 3 SCD2 versions!
        v001_cnt = gs.run_cypher(conn, gname, "MATCH (n:Variante {node_id: 'var-V-001'}) RETURN count(n)", ["c"])
        assert int(v001_cnt[0]["c"]) == 1
        obs_all = gs.run_cypher(conn, gname, "MATCH (n:ObservacionStock {node_id: 'obs-stock-V-001-FBA-US'}) RETURN n", ["n"])
        assert len(obs_all) == 3
        stock_vals = sorted(int(r["n"]["properties"]["stockVendible"]) for r in obs_all)
        assert stock_vals == [130, 137, 139]

        # Roll back synthetic batch 3 so production demo dataset remains at canonical 18:30
        conn.rollback()

    # 2. Corrupt incremental batch (RevisionETA without WAS_DERIVED_FROM) fails validation & rolls back atomically
    with get_conn(cfg) as conn:
        gs.apply_batch_scd2_in_tx(
            conn,
            store_id=DEFAULT_STORE_ID,
            batch_as_of=t3,
            nodes=[
                GraphNode(
                    "rev-CORRUPT-NO-PROV",
                    "RevisionETA",
                    {
                        "purchase_order_id": "PO-DEMO-20261116",
                        "llegadaPrevista": "2026-12-09T10:00:00Z",
                        "fechaConocimiento": t3,
                    },
                    allowed_roles=["Finanzas", "Compras"],
                )
            ],
            edges=[
                GraphEdge(
                    "PO-DEMO-20261116",
                    "rev-CORRUPT-NO-PROV",
                    "REVISION_ACTUAL",
                    "revisionActual",
                    {},
                    allowed_roles=["Finanzas", "Compras"],
                )
            ],
            graph_name=gname,
            full_snapshot=False,
        )
        bad_val = validate_age_graph_in_tx(conn, gname, t3, gs, store_id=DEFAULT_STORE_ID)
        assert bad_val.conforms is False
        assert any(v["rule"] == "mandatory_prov_evidence" for v in bad_val.violations)
        conn.rollback()

    # Verify tenant graph remained completely intact at 18:30 after rollback
    trav_after_rb = gs.traverse(as_of=None, role="Compras", node_id="PO-DEMO-20261116", max_hops=1)
    rev_nodes = [n for n in trav_after_rb["nodes"] if n["label"] == "RevisionETA"]
    assert len(rev_nodes) == 1
    assert rev_nodes[0]["properties"]["llegadaPrevista"] == "2026-12-03T10:00:00Z"


def test_05_gold_aged_stock_exposes_observed_unit_price_for_generic_simulator():
    cfg = get_settings()
    store = get_storage(cfg)
    ctx_fin = AccessGateContext(
        store_id=DEFAULT_STORE_ID,
        user_id="demo-finanzas",
        role="Finanzas",
        cut_t=CUT_AFTER,
        mode="ontologia",
        use_current_state=True,
    )

    res = execute_gold_sql(
        ctx_fin,
        cfg,
        store,
        "SELECT variant_id, cost_usd_cents, observed_unit_price_usd_cents FROM gold_stock_envejecido_cuts WHERE variant_id = 'V-076'",
    )
    assert res["status"] == "ok"
    assert res["row_count"] == 1
    assert int(res["rows"][0]["cost_usd_cents"]) == 1883
    assert int(res["rows"][0]["observed_unit_price_usd_cents"]) == 6026

    # Generic simulator uses observed_unit_price_usd_cents directly from Gold when list_price_usd is omitted
    sim = execute_scenario_simulation(
        ctx_fin,
        cfg,
        store,
        "clearance_margin_check",
        variant_id="V-076",
        route_id="SHOP-US",
        discount_pct=15.0,
        min_margin_pct=24.0,
    )
    assert sim["is_projection"] is True
    assert sim["list_price_usd"] == 60.26
    assert sim["price_source"] == "gold/parquet/gold_stock_envejecido_cuts.parquet (observed_unit_price_usd_cents)"
    assert sim["below_policy_floor"] is False
    assert sim["unit_contribution_pct"] >= 24.0
