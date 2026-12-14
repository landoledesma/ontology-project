from __future__ import annotations

import json
import zipfile

import pytest

from ecommerce_ontology_core.db import get_conn
from ecommerce_ontology_core.graph_store import GraphNode, PostgresAgeGraphStore
from ecommerce_ontology_core.models import CUT_AFTER, CUT_BEFORE
from ecommerce_ontology_core.settings import get_settings
from ecommerce_ontology_core.storage import get_storage
from ecommerce_ontology_pipeline.gold import build_gold_dbt
from ecommerce_ontology_pipeline.graph_validator import validate_age_graph_in_tx
from ecommerce_ontology_pipeline.ontology import build_and_publish_ontology
from ecommerce_ontology_pipeline.silver_cases_3b import build_silver_cases_3b
from ecommerce_ontology_worker.agent import run_analyst
from ecommerce_ontology_worker.eval_gate import run_evaluation_gate_full
from ecommerce_ontology_worker.policy import AccessGateContext
from ecommerce_ontology_worker.tools import (
    execute_gold_sql,
    execute_scenario_simulation,
    execute_sql_readonly_silver,
)


def _load_expected() -> dict:
    cfg = get_settings()
    with zipfile.ZipFile(cfg.resolve_dataset_zip(), "r") as zf:
        return json.loads(zf.read("expected.json").decode("utf-8"))


@pytest.fixture(scope="module")
def pipeline_3b_ready():
    cfg = get_settings()
    store = get_storage(cfg)
    silver_3b = build_silver_cases_3b(cfg, store)
    gold = build_gold_dbt(cfg, store)
    ont = build_and_publish_ontology(cfg, store)
    return {
        "cfg": cfg,
        "store": store,
        "silver_3b": silver_3b,
        "gold": gold,
        "ontology": ont,
        "expected": _load_expected(),
    }


def test_01_case6_meta_reconciliation_return_freight_and_support_lens(pipeline_3b_ready):
    q = "¿Cómo se compone la factura META-2026-11 y a qué pedidos corresponden los fletes de devolución?"
    r14, _ = run_analyst(question=q, role="Finanzas", cut_t=CUT_BEFORE, mode="ontologia")
    assert r14.status == "ok"
    meta_rec = r14.metrics["conciliacion_medios_meta"]
    assert int(meta_rec["meta_us_usd_cents"]) == 134870
    assert int(meta_rec["meta_mx_usd_cents"]) == 202244
    assert int(meta_rec["daily_spend_total_usd_cents"]) == 337114
    assert int(meta_rec["bill_total_usd_cents"]) == 337114
    assert int(meta_rec["reconciliation_diff_usd_cents"]) == 0
    assert r14.metrics["eventos_devolucion"]["count"] == 0

    r18, _ = run_analyst(question=q, role="Finanzas", cut_t=CUT_AFTER, mode="ontologia")
    assert r18.status == "ok"
    devs = {e["invoice_line_id"]: e for e in r18.metrics["eventos_devolucion"]["events"]}
    assert set(devs.keys()) == {"RET-81000004668", "RET-81000004472"}
    assert int(devs["RET-81000004668"]["return_freight_usd_cents"]) == 735
    assert devs["RET-81000004668"]["policy_verdict"] == "esperado"
    assert devs["RET-81000004668"]["restock_type"] == "NO_RESTOCK"
    assert int(devs["RET-81000004472"]["return_freight_usd_cents"]) == 735
    assert devs["RET-81000004472"]["policy_verdict"] == "revisar_excepcion"
    assert int(devs["RET-81000004472"]["transit_days"]) == 5
    assert devs["RET-81000004472"]["segment"] == "reseller"

    r_sop, _ = run_analyst(
        question="¿Qué estado tiene el pedido 61000042265 frente a la política de devoluciones y SLA?",
        role="Soporte",
        cut_t=CUT_AFTER,
        mode="ontologia",
    )
    assert r_sop.status == "ok"
    sop_orders = r_sop.metrics["consulta_soporte_pedido"]["orders"]
    assert len(sop_orders) == 1
    assert sop_orders[0]["ticket_id"] == "TKT-00184"
    assert int(sop_orders[0]["transit_days"]) == 5
    assert sop_orders[0]["within_standard_sla"] is True
    assert "cogs" not in json.dumps(sop_orders).lower()

    r_sop_bad, _ = run_analyst(
        question="Muéstrame COGS, margen y facturas en QuickBooks para el pedido 61000042265",
        role="Soporte",
        cut_t=CUT_AFTER,
        mode="ontologia",
    )
    assert r_sop_bad.status == "denied"


def test_02_case7_v076_aged_stock_and_24pct_policy_simulator(pipeline_3b_ready):
    exp_aged = pipeline_3b_ready["expected"]["cases"]["aged_variant"]
    assert exp_aged == "V-076"

    r, _ = run_analyst(
        question="¿Qué inventario envejecido tiene V-076 y qué descuento puedo ofrecer respetando el piso de contribución?",
        role="Finanzas",
        cut_t=CUT_AFTER,
        mode="ontologia",
    )
    assert r.status == "ok"
    assert r.is_projection is True
    v76 = r.metrics["stock_envejecido"]
    assert v76["variant_id"] == "V-076"
    assert int(v76["available_3pl_us"]) == 284
    assert int(v76["available_fba_us"]) == 238
    assert int(v76["available_total"]) == 522
    assert int(v76["inventory_cost_total_usd_cents"]) == 982926
    assert v76["last_shipment_date"] == "2026-10-18"
    assert v76["coverage_status"] == "sin ritmo observable"

    cfg = pipeline_3b_ready["cfg"]
    store = pipeline_3b_ready["store"]
    ctx = AccessGateContext(store_id="taller-brumaveta", user_id="demo-finanzas", role="Finanzas", cut_t=CUT_AFTER, mode="ontologia")
    sim_ok = execute_scenario_simulation(ctx, cfg, store, "clearance_margin_check", variant_id="V-076", route_id="SHOP-US", discount_pct=15.0, min_margin_pct=24.0)
    assert sim_ok["is_projection"] is True
    assert sim_ok["below_policy_floor"] is False
    assert sim_ok["unit_contribution_pct"] >= 24.0
    assert sim_ok["cost_source"] == "gold/parquet/gold_stock_envejecido_cuts.parquet"
    assert "operations_3pl_rate_card.parquet" in sim_ok["logistics_source"]

    sim_breach = execute_scenario_simulation(ctx, cfg, store, "clearance_margin_check", variant_id="V-076", route_id="SHOP-US", discount_pct=45.0, min_margin_pct=24.0)
    assert sim_breach["is_projection"] is True
    assert sim_breach["below_policy_floor"] is True
    assert sim_breach["unit_contribution_pct"] < 24.0


def test_03_case8_three_pl_audit_exact_and_rbac(pipeline_3b_ready):
    exp = pipeline_3b_ready["expected"]["cases"]["three_pl_audit"]
    q = "Audita las facturas de 3PL-US del 1 al 12 de noviembre en SHOP-US contra el tarifario contratado. ¿Cuánto podemos reclamar?"

    r, _ = run_analyst(question=q, role="Finanzas", cut_t=CUT_BEFORE, mode="ontologia")
    assert r.status == "ok"
    s = r.metrics["auditoria_3pl_resumen"]["summary"]
    assert int(s["oversize_miscalibrated_lines"]) == exp["oversize_miscalibrated_lines"] == 58
    assert int(s["oversize_overcharge_usd_cents"]) == exp["oversize_overcharge_usd_cents"] == 24360
    assert int(s["max_actual_weight_g"]) == exp["max_actual_weight_g"] == 167
    assert int(s["cancelled_pick_fee_lines"]) == exp["cancelled_pick_fee_lines"] == 6
    assert int(s["cancelled_overcharge_usd_cents"]) == exp["cancelled_overcharge_usd_cents"] == 1500
    assert int(s["total_disputable_lines"]) == exp["total_disputable_lines"] == 64
    assert int(s["total_disputable_usd_cents"]) == exp["total_disputable_usd_cents"] == 25860

    r_mkt, _ = run_analyst(question=q, role="Marketing", cut_t=CUT_BEFORE, mode="ontologia")
    assert r_mkt.status == "denied"
    r_sop, _ = run_analyst(question=q, role="Soporte", cut_t=CUT_BEFORE, mode="ontologia")
    assert r_sop.status == "denied"


def test_04_case9_mobile_cro_funnel_and_v001_v005_upsell(pipeline_3b_ready):
    exp = pipeline_3b_ready["expected"]["cases"]["mobile_cro_friction"]
    q = "¿Por qué convierte mal en móvil SHOP-US y qué complemento poscompra propondrías para V-001?"

    r, _ = run_analyst(question=q, role="Marketing", cut_t=CUT_BEFORE, mode="ontologia")
    assert r.status == "ok"
    fn = r.metrics["embudo_cro_movil"]["funnel_by_group_device"]
    for key, exp_vals in exp["funnel_by_group_device"].items():
        assert int(fn[key]["pdp_views"]) == exp_vals["pdp_views"]
        assert int(fn[key]["add_to_cart"]) == exp_vals["add_to_cart"]
        assert int(fn[key]["begin_checkout"]) == exp_vals["begin_checkout"]
        assert int(fn[key]["purchases"]) == exp_vals["purchases"]
        assert float(fn[key]["pdp_to_atc_pct"]) == exp_vals["pdp_to_atc_pct"]
        assert float(fn[key]["session_to_purchase_pct"]) == exp_vals["session_to_purchase_pct"]

    top_comp = r.metrics["afinidad_poscompra"]["top_complement"]
    assert top_comp["variant_id"] == exp["top_cross_product_copurchase_with_v001"]["variant_id"] == "V-005"
    assert top_comp["title"] == exp["top_cross_product_copurchase_with_v001"]["title"]
    assert int(top_comp["shared_shopify_orders"]) == exp["top_cross_product_copurchase_with_v001"]["shared_shopify_orders"] == 175


def test_05_full_evaluation_gate_all_8_controls_and_16_questions(pipeline_3b_ready):
    report = run_evaluation_gate_full()
    assert report["control_cases_total"] == 9
    assert report["control_cases_passed"] == 9
    assert report["questions_16_total"] == 16
    assert report["questions_16_ok"] == 16


def test_06_negative_postgres_validator_cases_3b_rules():
    cfg = get_settings()
    gs = PostgresAgeGraphStore(cfg)

    # Negative 1: CargoFleteRetorno typed as Reembolso MUST fail
    with get_conn(cfg) as conn:
        gs.replace_cut_graph_in_tx(
            conn,
            CUT_AFTER,
            [GraphNode("cf-bad", "CargoFleteRetorno", {"dictamenPolitica": "esperado"}, ["Finanzas"], extra_labels=["Reembolso"])],
            [],
            graph_name="brumaveta_neg_3b_1",
        )
        res1 = validate_age_graph_in_tx(conn, "brumaveta_neg_3b_1", CUT_AFTER, gs)
        assert res1.conforms is False
        assert any(v["rule"] == "return_freight_not_refund" for v in res1.violations)
        conn.rollback()

    # Negative 2: DisputaCargo3PL with montoDisputableUsdCents <= 0 MUST fail
    with get_conn(cfg) as conn:
        gs.replace_cut_graph_in_tx(
            conn,
            CUT_AFTER,
            [GraphNode("d-bad", "DisputaCargo3PL", {"montoDisputableUsdCents": 0, "estadoDisputa": "detectada"}, ["Finanzas"])],
            [],
            graph_name="brumaveta_neg_3b_2",
        )
        res2 = validate_age_graph_in_tx(conn, "brumaveta_neg_3b_2", CUT_AFTER, gs)
        assert res2.conforms is False
        assert any(v["rule"] == "dispute_positive_amount" for v in res2.violations)
        conn.rollback()

    # Negative 3: HipotesisExperimento without requiereAprobacionHumana=true MUST fail
    with get_conn(cfg) as conn:
        gs.replace_cut_graph_in_tx(
            conn,
            CUT_AFTER,
            [GraphNode("h-bad", "HipotesisExperimento", {"metricaPrimaria": "contribucion", "requiereAprobacionHumana": False}, ["Finanzas"])],
            [],
            graph_name="brumaveta_neg_3b_3",
        )
        res3 = validate_age_graph_in_tx(conn, "brumaveta_neg_3b_3", CUT_AFTER, gs)
        assert res3.conforms is False
        assert any(v["rule"] == "hypothesis_requires_human_approval" for v in res3.violations)
        conn.rollback()


def test_07_generic_gold_sql_executive_ads_inventory_and_cte_silver(pipeline_3b_ready):
    cfg = pipeline_3b_ready["cfg"]
    store = pipeline_3b_ready["store"]
    ctx_fin = AccessGateContext(
        store_id="taller-brumaveta",
        user_id="demo-finanzas",
        role="Finanzas",
        cut_t=CUT_AFTER,
        mode="ontologia",
    )

    # 1. Paid media performance via generic query_gold_sql
    ads = execute_gold_sql(
        ctx_fin,
        cfg,
        store,
        """
        SELECT platform, SUM(nov_spend_usd_cents) AS spend,
               SUM(nov_attributed_subtotal_usd_cents) AS rev,
               MAX(utm_attributed_orders_nov) AS utm_ord,
               MAX(total_shopify_paid_orders_nov) AS tot_ord
        FROM gold_desempeno_pauta_cuts
        GROUP BY platform
        """,
    )
    assert ads["status"] == "ok"
    plats = {r["platform"]: r for r in ads["rows"]}
    assert plats["meta_ads"]["spend"] == 337114
    assert plats["google_ads"]["spend"] == 168115
    assert plats["meta_ads"]["utm_ord"] == 571
    assert plats["meta_ads"]["tot_ord"] == 1233
    assert (plats["google_ads"]["rev"] / plats["google_ads"]["spend"]) > (plats["meta_ads"]["rev"] / plats["meta_ads"]["spend"])

    # 2. Executive MTD summary & monthly targets via generic query_gold_sql
    exec_m = execute_gold_sql(
        ctx_fin,
        cfg,
        store,
        "SELECT SUM(mtd_paid_orders) AS ord FROM gold_resumen_ejecutivo_cuts",
    )
    assert exec_m["rows"][0]["ord"] > 1800
    tgts = execute_gold_sql(ctx_fin, cfg, store, "SELECT COUNT(*) AS n FROM operations_targets WHERE period = '2026-11'")
    assert tgts["rows"][0]["n"] == 6

    # 3. Lowest coverage & aged slow movers via generic query_gold_sql
    low_cov = execute_gold_sql(
        ctx_fin,
        cfg,
        store,
        "SELECT variant_id FROM gold_cobertura_dias_cuts WHERE pool_id = 'FBA-US' AND coverage_days IS NOT NULL ORDER BY coverage_days ASC LIMIT 1",
    )
    assert low_cov["rows"][0]["variant_id"] == "V-001"
    aged = execute_gold_sql(
        ctx_fin,
        cfg,
        store,
        "SELECT variant_id FROM gold_stock_envejecido_cuts WHERE coverage_status = 'sin ritmo observable' ORDER BY inventory_cost_total_usd_cents DESC LIMIT 1",
    )
    assert aged["rows"][0]["variant_id"] == "V-076"

    # 4. Read-only WITH CTE allowed fairly in text_to_sql_silver baseline
    ctx_sql = AccessGateContext(
        store_id="taller-brumaveta",
        user_id="demo-finanzas",
        role="Finanzas",
        cut_t=CUT_AFTER,
        mode="text_to_sql_silver",
    )
    cte_res = execute_sql_readonly_silver(
        ctx_sql,
        cfg,
        store,
        "WITH c AS (SELECT COUNT(*) AS n FROM operations_targets) SELECT n FROM c",
    )
    assert cte_res["row_count"] == 1
    assert cte_res["rows"][0]["n"] == 150
