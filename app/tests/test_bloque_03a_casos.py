from __future__ import annotations

import json
import zipfile

import pytest
from rdflib import Graph, Literal
from rdflib.namespace import PROV, RDF, XSD

from ecommerce_ontology_core.models import CUT_AFTER, CUT_BEFORE
from ecommerce_ontology_core.settings import get_settings
from ecommerce_ontology_core.storage import get_storage
from ecommerce_ontology_pipeline.gold import build_gold_dbt
from ecommerce_ontology_pipeline.ontology import BV, EO, build_and_publish_ontology, validate_graph_shacl
from ecommerce_ontology_pipeline.silver_cases_3a import build_silver_cases_3a
from ecommerce_ontology_worker.agent import run_analyst


def _load_expected() -> dict:
    cfg = get_settings()
    with zipfile.ZipFile(cfg.resolve_dataset_zip(), "r") as zf:
        return json.loads(zf.read("expected.json").decode("utf-8"))


@pytest.fixture(scope="module")
def pipeline_3a_ready():
    cfg = get_settings()
    store = get_storage(cfg)
    silver_3a = build_silver_cases_3a(cfg, store)
    gold = build_gold_dbt(cfg, store)
    ont = build_and_publish_ontology(cfg, store)
    return {
        "cfg": cfg,
        "store": store,
        "silver_3a": silver_3a,
        "gold": gold,
        "ontology": ont,
        "expected": _load_expected(),
    }


def test_01_case2_late_shopify_refund_bitemporal_isolation(pipeline_3a_ready):
    exp = pipeline_3a_ready["expected"]["cases"]["late_refund"]
    q = "¿En qué corte se puede incluir el reembolso Shopify 81000004668 del pedido 61000044156?"

    # Cut 14:00 MUST NOT include refund 81000004668 (even after delta 18:30 is loaded!)
    r14, _ = run_analyst(question=q, role="Finanzas", cut_t=CUT_BEFORE, mode="ontologia")
    assert r14.status == "ok"
    m14 = r14.metrics["reembolso_al_corte"]
    assert m14["visible_at_cut"] is False
    assert m14["count"] == 0
    assert r14.metrics["rdf_reembolso_corte"] == []

    # Cut 18:30 MUST include refund 81000004668 EXACTLY ONCE with exact effective_at, known_at, amount_minor
    r18, _ = run_analyst(question=q, role="Finanzas", cut_t=CUT_AFTER, mode="ontologia")
    assert r18.status == "ok"
    m18 = r18.metrics["reembolso_al_corte"]
    assert m18["visible_at_cut"] is True
    assert m18["count"] == 1
    rec = m18["records"][0]
    assert rec["refund_id"] == exp["id"]
    assert rec["order_id"] == exp["order_id"]
    assert int(rec["amount_minor"]) == exp["amount_minor"]
    assert rec["effective_at"] == exp["effective_at"]
    assert rec["known_at"] == exp["known_at"]
    assert rec["restock_type"] == "NO_RESTOCK"
    assert len(r18.citations) >= 1


def test_02_case3_buen_fin_mx_2025_vs_2026_exact_to_the_cent(pipeline_3a_ready):
    exp_top = pipeline_3a_ready["expected"]["cases"]["buen_fin_2026_mx_topline"]
    exp_coh = pipeline_3a_ready["expected"]["cases"]["buen_fin_mx_comparable_cohorts"]

    q = "¿Qué cambió en la contribución de México entre Buen Fin 2025 y 2026?"
    res, _ = run_analyst(question=q, role="Finanzas", cut_t=CUT_AFTER, mode="ontologia")
    assert res.status == "ok"
    bf = res.metrics["puente_buen_fin_mx"]

    # Topline 2026 exact check
    for route in ("SHOP-MX", "AMZ-MX-REMOTE"):
        assert int(bf["topline_2026"][route]["paid_orders"]) == exp_top[route]["paid_orders"]
        assert int(bf["topline_2026"][route]["net_merchandise_before_refunds_minor"]) == exp_top[route]["net_merchandise_before_refunds_minor"]

    # Comparable cohorts 2025 and 2026 exact to the penny!
    for yr in ("2025", "2026"):
        c_act = bf["cohorts"][yr]
        c_exp = exp_coh[yr]
        assert int(c_act["shop_mx_paid_orders"]) == c_exp["routes"]["SHOP-MX"]["paid_orders"]
        assert int(c_act["amz_mx_paid_orders"]) == c_exp["routes"]["AMZ-MX-REMOTE"]["paid_orders"]
        assert int(c_act["shop_mx_merchandise_after_refunds_usd_cents"]) == c_exp["routes"]["SHOP-MX"]["merchandise_after_refunds_usd_cents"]
        assert int(c_act["amz_mx_merchandise_after_refunds_usd_cents"]) == c_exp["routes"]["AMZ-MX-REMOTE"]["merchandise_after_refunds_usd_cents"]
        assert int(c_act["shop_mx_contribution_usd_cents"]) == c_exp["routes"]["SHOP-MX"]["contribution_before_media_and_aggregate_surcharges_usd_cents"]
        assert int(c_act["amz_mx_contribution_usd_cents"]) == c_exp["routes"]["AMZ-MX-REMOTE"]["contribution_before_media_and_aggregate_surcharges_usd_cents"]
        assert int(c_act["total_merchandise_after_refunds_usd_cents"]) == c_exp["merchandise_after_refunds_usd_cents"]
        assert int(c_act["market_media_usd_cents"]) == c_exp["market_media_usd_cents"]
        assert int(c_act["aggregate_carrier_surcharge_usd_cents"]) == c_exp["aggregate_carrier_surcharge_usd_cents"]
        assert int(c_act["consolidated_contribution_usd_cents"]) == c_exp["contribution_after_media_and_aggregate_surcharges_usd_cents"]

    assert int(bf["cohorts"]["2025"]["consolidated_contribution_usd_cents"]) == 2297134
    assert int(bf["cohorts"]["2026"]["consolidated_contribution_usd_cents"]) == 1921454
    assert int(bf["cohorts"]["2026"]["aggregate_carrier_surcharge_usd_cents"]) == 182400

    # Verify carrier_invoice.pdf + email_3pl_peak_surcharge_sla.md PROV-O citations
    cited = {c.source_path for c in res.citations}
    assert any("carrier_invoice.pdf" in s for s in cited)
    assert any("email_3pl_peak_surcharge_sla.md" in s for s in cited)


def test_03_case4_cash_due_date_vs_amazon_mx_estimate_and_rbac(pipeline_3a_ready):
    exp = pipeline_3a_ready["expected"]["cases"]["late_cost"]
    q = "¿Puede la próxima liquidación estimada de Amazon México cubrir BILL-01608 a tiempo?"

    # Cut 14:00: BILL-01608 NOT visible yet
    r14, _ = run_analyst(question=q, role="Finanzas", cut_t=CUT_BEFORE, mode="ontologia")
    assert r14.status == "ok"
    m14 = r14.metrics["flujo_caja_vencimiento"]
    assert m14["late_cost_bill_id"] is None
    assert m14["amazon_mx_is_estimate"] is True
    assert m14["next_amazon_mx_estimate_at"] == exp["next_amazon_mx_estimate"]

    # Cut 18:30: BILL-01608 visible (due 2026-11-25, $1,824.00) vs amazon-mx estimate 2026-11-27
    r18, _ = run_analyst(question=q, role="Finanzas", cut_t=CUT_AFTER, mode="ontologia")
    assert r18.status == "ok"
    m18 = r18.metrics["flujo_caja_vencimiento"]
    assert m18["late_cost_bill_id"] == exp["bill"]
    assert int(m18["late_cost_amount_usd_cents"]) == exp["amount_usd_cents"]
    assert m18["late_cost_due_date"] == exp["due_date"]
    assert m18["late_cost_known_at"] == exp["known_at"]
    assert m18["next_amazon_mx_estimate_at"] == exp["next_amazon_mx_estimate"]
    assert m18["amazon_mx_is_estimate"] is True
    assert int(m18["checking_usd_cents"]) > 100_000_000  # Checking 100 balance present

    # RBAC: Marketing and Soporte MUST be blocked!
    r_mkt, _ = run_analyst(question=q, role="Marketing", cut_t=CUT_AFTER, mode="ontologia")
    assert r_mkt.status == "denied"
    r_sop, _ = run_analyst(question=q, role="Soporte", cut_t=CUT_AFTER, mode="ontologia")
    assert r_sop.status == "denied"


def test_04_case5_po00663_two_invoices_93720_never_deduplicated(pipeline_3a_ready):
    q = "¿Por qué hay dos facturas del proveedor por USD 937.20 en PO-00663 y cuál estaba pendiente en cada corte?"

    # Cut 14:00: BOTH invoices survive separately; BILL-00706 balance=0, BILL-00712 balance=93720
    r14, _ = run_analyst(question=q, role="Finanzas", cut_t=CUT_BEFORE, mode="ontologia")
    assert r14.status == "ok"
    inv14 = {r["bill_id"]: r for r in r14.metrics["conciliacion_po_facturas"]["invoices"]}
    assert set(inv14.keys()) == {"BILL-00706", "BILL-00712"}
    assert int(inv14["BILL-00706"]["total_usd_cents"]) == 93720
    assert int(inv14["BILL-00706"]["balance_usd_cents"]) == 0
    assert inv14["BILL-00706"]["receipt_id"] == "R-00706"
    assert int(inv14["BILL-00712"]["total_usd_cents"]) == 93720
    assert int(inv14["BILL-00712"]["balance_usd_cents"]) == 93720
    assert inv14["BILL-00712"]["receipt_id"] == "R-00712"
    assert inv14["BILL-00712"]["payment_id"] is None

    # Cut 18:30: BILL-00712 balance becomes 0 via BP-BILL-00712; both invoices still exist
    r18, _ = run_analyst(question=q, role="Finanzas", cut_t=CUT_AFTER, mode="ontologia")
    assert r18.status == "ok"
    inv18 = {r["bill_id"]: r for r in r18.metrics["conciliacion_po_facturas"]["invoices"]}
    assert set(inv18.keys()) == {"BILL-00706", "BILL-00712"}
    assert int(inv18["BILL-00712"]["balance_usd_cents"]) == 0
    assert inv18["BILL-00712"]["payment_id"] == "BP-BILL-00712"

    # Compras is allowed to inspect PO-00663; Marketing is denied
    r_comp, _ = run_analyst(question=q, role="Compras", cut_t=CUT_AFTER, mode="ontologia")
    assert r_comp.status == "ok"
    r_mkt, _ = run_analyst(question=q, role="Marketing", cut_t=CUT_AFTER, mode="ontologia")
    assert r_mkt.status == "denied"


def test_05_negative_shacl_cases_3a_rules():
    # Negative 1: RecargoRuta linked to a Pedido (prorating) MUST FAIL SHACL
    g1 = Graph()
    g1.add((BV["surch-bad"], RDF.type, EO.RecargoRuta))
    g1.add((BV["surch-bad"], EO.aplicaARuta, BV["ruta-SHOP-MX"]))
    g1.add((BV["surch-bad"], EO.monedaOrigen, Literal("USD", datatype=XSD.string)))
    g1.add((BV["surch-bad"], EO.refierePedido, BV["order-1"]))
    g1.add((BV["ruta-SHOP-MX"], RDF.type, EO.Ruta))
    g1.add((BV["surch-bad"], PROV.wasDerivedFrom, BV["ev-1"]))
    g1.add((BV["ev-1"], RDF.type, EO.Evidencia))
    g1.add((BV["ev-1"], EO.rutaFuente, Literal("x.csv", datatype=XSD.string)))
    g1.add((BV["ev-1"], EO.localizador, Literal("row:2", datatype=XSD.string)))
    g1.add((BV["ev-1"], EO.fechaConocimiento, Literal("2026-11-23T16:30:00Z", datatype=XSD.dateTime)))
    conforms1, _ = validate_graph_shacl(g1)
    assert conforms1 is False

    # Negative 2: EstimacionLiquidacion classified as DepositoBancario MUST FAIL SHACL
    g2 = Graph()
    g2.add((BV["est-bad"], RDF.type, EO.EstimacionLiquidacion))
    g2.add((BV["est-bad"], RDF.type, EO.DepositoBancario))
    g2.add((BV["est-bad"], EO.fechaEsperada, Literal("2026-11-27T15:00:00Z", datatype=XSD.dateTime)))
    g2.add((BV["est-bad"], EO.corteEstimacion, Literal("2026-11-23T18:30:00Z", datatype=XSD.dateTime)))
    g2.add((BV["est-bad"], PROV.wasDerivedFrom, BV["ev-2"]))
    g2.add((BV["ev-2"], RDF.type, EO.Evidencia))
    g2.add((BV["ev-2"], EO.rutaFuente, Literal("x.csv", datatype=XSD.string)))
    g2.add((BV["ev-2"], EO.localizador, Literal("row:2", datatype=XSD.string)))
    g2.add((BV["ev-2"], EO.fechaConocimiento, Literal("2026-11-23T18:30:00Z", datatype=XSD.dateTime)))
    conforms2, _ = validate_graph_shacl(g2)
    assert conforms2 is False
