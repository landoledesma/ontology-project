from __future__ import annotations

from pathlib import Path

import pytest

from ecommerce_ontology_api.graph_view import build_instances_graph, build_schema_graph
from ecommerce_ontology_core.db import get_conn
from ecommerce_ontology_core.graph_store import GraphNode, PostgresAgeGraphStore
from ecommerce_ontology_core.models import CUT_AFTER, CUT_BEFORE, RunResult
from ecommerce_ontology_core.settings import get_settings
from ecommerce_ontology_core.storage import get_storage
from ecommerce_ontology_pipeline.graph_validator import GraphValidationError
from ecommerce_ontology_pipeline.ontology import build_and_publish_ontology
from ecommerce_ontology_worker.ambiguous_eval import _score_holdout, run_holdout_benchmark
from ecommerce_ontology_worker.policy import AccessDeniedError, AccessGateContext
from ecommerce_ontology_worker.tools import (
    execute_evidence_search,
    execute_gold_sql,
    execute_graph_search,
    execute_graph_traverse,
    execute_inspect_catalog,
    execute_sql_readonly_gold_baseline,
    execute_sql_readonly_silver,
)


def test_01_gold_sql_blocks_cross_cut_leak_even_with_explicit_where_and_enforces_rbac():
    cfg = get_settings()
    store = get_storage(cfg)

    ctx_14 = AccessGateContext(
        store_id="taller-brumaveta",
        user_id="demo-compras",
        role="Compras",
        cut_t=CUT_BEFORE,
        mode="ontologia",
    )

    # Attempt to explicitly query 18:30 rows during a 14:00 session MUST return 0 rows!
    leak_attempt = execute_gold_sql(
        ctx_14,
        cfg,
        store,
        f"SELECT * FROM gold_cobertura_dias_cuts WHERE cut_t = '{CUT_AFTER}'",
    )
    assert leak_attempt["status"] == "ok"
    assert leak_attempt["row_count"] == 0

    leak_po = execute_gold_sql(
        ctx_14,
        cfg,
        store,
        f"SELECT * FROM gold_reposicion_abierta_cuts WHERE cut_t = '{CUT_AFTER}' AND purchase_order_id = 'PO-DEMO-20261116'",
    )
    assert leak_po["status"] == "ok"
    assert leak_po["row_count"] == 0

    # Normal query at 14:00 sees ONLY 14:00 data (available=139, ETA=2026-11-27) without needing WHERE cut_t!
    ok_14 = execute_gold_sql(
        ctx_14,
        cfg,
        store,
        "SELECT cut_t, available, coverage_days FROM gold_cobertura_dias_cuts WHERE variant_id = 'V-001' AND pool_id = 'FBA-US'",
    )
    assert ok_14["row_count"] == 1
    assert ok_14["rows"][0]["cut_t"] == CUT_BEFORE
    assert ok_14["rows"][0]["available"] == 139

    # Direct read_parquet bypass MUST be blocked
    with pytest.raises(AccessDeniedError):
        execute_gold_sql(ctx_14, cfg, store, "SELECT * FROM read_parquet('gold_caja_tesoreria_cuts.parquet')")

    # RBAC: Compras MUST NOT access Finanzas-only Gold tables (gold_caja_tesoreria_cuts)
    with pytest.raises(AccessDeniedError):
        execute_gold_sql(ctx_14, cfg, store, "SELECT * FROM gold_caja_tesoreria_cuts")

    # RBAC: Marketing MUST NOT access COGS / stock_envejecido
    ctx_mkt = AccessGateContext(
        store_id="taller-brumaveta",
        user_id="demo-marketing",
        role="Marketing",
        cut_t=CUT_AFTER,
        mode="ontologia",
    )
    with pytest.raises(AccessDeniedError):
        execute_gold_sql(ctx_mkt, cfg, store, "SELECT * FROM gold_stock_envejecido_cuts")


def test_02_traverse_graph_rejects_max_hops_gt_3_and_enforces_rbac():
    cfg = get_settings()
    ctx_fin = AccessGateContext(
        store_id="taller-brumaveta",
        user_id="demo-finanzas",
        role="Finanzas",
        cut_t=CUT_AFTER,
        mode="ontologia",
    )

    # Reject max_hops > 3 and max_hops < 1
    with pytest.raises(ValueError):
        execute_graph_traverse(ctx_fin, cfg, node_id="PO-00663", max_hops=4)
    with pytest.raises(ValueError):
        execute_graph_traverse(ctx_fin, cfg, node_id="PO-00663", max_hops=0)

    # Multi-hop traversal (max_hops=3) on PO-00663 discovers receipts, bills, payments, and PDF evidences
    trav = execute_graph_traverse(ctx_fin, cfg, node_id="PO-00663", max_hops=3)
    assert trav["status"] == "ok"
    assert trav["backend"] == "postgresql_apache_age"
    node_ids = {n["node_id"] for n in trav["nodes"]}
    assert "rec-R-00706" in node_ids
    assert "rec-R-00712" in node_ids
    assert "bill-BILL-00706" in node_ids
    assert "bill-BILL-00712" in node_ids
    assert "pay-BP-BILL-00712" in node_ids
    assert len(trav["evidence_ids"]) >= 3

    # RBAC: Soporte MUST NOT see financial nodes in search_graph or traverse_graph
    ctx_sop = AccessGateContext(
        store_id="taller-brumaveta",
        user_id="demo-soporte",
        role="Soporte",
        cut_t=CUT_AFTER,
        mode="ontologia",
    )
    sop_bills = execute_graph_search(ctx_sop, cfg, query="BILL", label="FacturaProveedor")
    assert sop_bills["count"] == 0
    sop_trav_po = execute_graph_traverse(ctx_sop, cfg, node_id="PO-00663", max_hops=2)
    assert sop_trav_po["nodes"] == []
    assert sop_trav_po.get("filtered_by_rbac") is True


def test_03_evidence_search_and_catalog_respect_cut_and_rbac():
    cfg = get_settings()
    ctx_comp_14 = AccessGateContext(
        store_id="taller-brumaveta",
        user_id="demo-compras",
        role="Compras",
        cut_t=CUT_BEFORE,
        mode="ontologia",
    )
    ctx_comp_18 = AccessGateContext(
        store_id="taller-brumaveta",
        user_id="demo-compras",
        role="Compras",
        cut_t=CUT_AFTER,
        mode="ontologia",
    )
    ctx_sop_18 = AccessGateContext(
        store_id="taller-brumaveta",
        user_id="demo-soporte",
        role="Soporte",
        cut_t=CUT_AFTER,
        mode="ontologia",
    )

    # At 14:00, SUP-FILO MOQ email MUST NOT appear
    ev14 = execute_evidence_search(ctx_comp_14, cfg, query="MOQ SUP-FILO supplier_eta_update")
    ev14_sources = {e["source_path"] for e in ev14["evidences"]}
    assert not any("supplier_eta_update.pdf" in s for s in ev14_sources)
    assert not any("email_supplier_v001_batch_terms.md" in s for s in ev14_sources)

    # At 18:30, SUP-FILO email & PDF appear for Compras
    ev18 = execute_evidence_search(ctx_comp_18, cfg, query="MOQ SUP-FILO")
    ev18_sources = {e["source_path"] for e in ev18["evidences"]}
    assert any("email_supplier_v001_batch_terms.md" in s for s in ev18_sources)

    # Soporte cannot find financial/3PL rate card evidence
    ev_sop_3pl = execute_evidence_search(ctx_sop_18, cfg, query="3pl_rate_card carrier_invoice")
    assert ev_sop_3pl["count"] == 0

    # inspect_semantic_catalog filters tables and glossary by role
    cat_sop = execute_inspect_catalog(ctx_sop_18, cfg)
    assert list(cat_sop["gold_tables"].keys()) == ["gold_consulta_soporte_pedido_cuts"]
    assert "saldo_conciliado" not in cat_sop["terms"]


def test_04_build_and_publish_rolls_back_on_invalid_revision_and_preserves_valid_graph():
    cfg = get_settings()
    store = get_storage(cfg)
    gs = PostgresAgeGraphStore(cfg)

    before_nodes, _ = gs.get_subgraph(cut_t=CUT_AFTER, role="Finanzas")
    before_count = len(before_nodes)
    assert before_count > 100

    def _inject_orphan_revision(con, canonical_cut, builder, silver_dir):
        # Inject a RevisionETA without any WAS_DERIVED_FROM evidence!
        builder.add_node(
            "rev-ORPHAN-INJECTED",
            "RevisionETA",
            {"llegadaPrevista": "2026-12-09T10:00:00Z", "fechaConocimiento": canonical_cut},
            allowed_roles=["Finanzas", "Compras"],
        )
        return []

    with pytest.raises(GraphValidationError, match="mandatory_prov_evidence"):
        build_and_publish_ontology(cfg, store, cuts=(CUT_AFTER,), extra_cut_builder=_inject_orphan_revision)

    # Confirm the invalid publish was ROLLED BACK and the previously published valid graph survived intact!
    after_nodes, _ = gs.get_subgraph(cut_t=CUT_AFTER, role="Finanzas")
    assert len(after_nodes) == before_count
    assert all(n["node_id"] != "rev-ORPHAN-INJECTED" for n in after_nodes)

    # Confirm the blocked failure was audited in ontology.graph_validations
    with get_conn(cfg) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT conforms, report_text FROM ontology.graph_validations WHERE conforms = FALSE ORDER BY id DESC LIMIT 1"
            )
            row = cur.fetchone()
            assert row is not None
            assert row["conforms"] is False
            assert "rev-ORPHAN-INJECTED" in row["report_text"]


def test_05_fair_gold_baseline_and_3way_holdout_benchmark():
    cfg = get_settings()
    store = get_storage(cfg)

    # Fair text_to_sql_gold sees BOTH cuts when not filtered manually (proving no auto-cut injection)
    ctx_gold = AccessGateContext(
        store_id="taller-brumaveta",
        user_id="demo-finanzas",
        role="Finanzas",
        cut_t=CUT_BEFORE,
        mode="text_to_sql_gold",
    )
    both_cuts = execute_sql_readonly_gold_baseline(
        ctx_gold,
        cfg,
        store,
        "SELECT DISTINCT cut_t FROM gold_cobertura_dias_cuts ORDER BY cut_t",
    )
    assert both_cuts["row_count"] == 2

    # Run full 3-way Holdout unseen suite in mock mode ($0 USD)
    mock_cfg = cfg.model_copy(
        update={"langfuse_public_key": "", "langfuse_secret_key": "", "otel_exporter_otlp_endpoint": ""}
    )
    report = run_holdout_benchmark(
        modes=("ontologia", "text_to_sql_gold", "text_to_sql_silver"),
        provider_override="mock",
        settings=mock_cfg,
        storage=store,
    )
    by_mode = report["by_mode"]
    assert by_mode["ontologia"]["total"] == 7
    assert by_mode["ontologia"]["passed"] == 7
    assert by_mode["ontologia"]["cut_leak_free_count"] == 7
    assert by_mode["ontologia"]["citations_verified_total"] >= 5

    # Fair Gold baseline ties ontologia on tabular HOLD-01, while losing on doc/lineage Holdout cases!
    by_case_gold = {
        r["case_id"]: r for r in report["results"] if r["mode"] == "text_to_sql_gold"
    }
    assert by_case_gold["HOLD-01_top_skus_excl_v001"]["passed"] is True
    assert by_case_gold["HOLD-04_bitemporal_doc_1830"]["passed"] is False
    assert by_case_gold["HOLD-05_multihop_po00663_lineage"]["passed"] is False
    assert by_mode["ontologia"]["passed"] > by_mode["text_to_sql_gold"]["passed"] >= by_mode["text_to_sql_silver"]["passed"]


def test_06_graph_view_reads_from_age_and_zero_rdflib_in_runtime():
    cfg = get_settings()
    store = get_storage(cfg)

    schema = build_schema_graph()
    assert schema["backend"] == "postgresql_apache_age"
    assert schema["stats"]["node_count"] >= 20

    inst = build_instances_graph(cfg, store, cut_t=CUT_AFTER, role="Finanzas", scope="focus")
    assert inst["backend"] == "postgresql_apache_age"
    assert inst["graph_name"] == "tenant_taller_brumaveta"
    assert inst["stats"]["node_count"] >= 30
    assert inst["stats"]["delta_new_nodes"] >= 5

    # Verify zero rdflib/pyshacl runtime imports across packages/ and services/
    app_root = Path(__file__).resolve().parents[1]
    for folder in ("packages", "services"):
        for pyfile in (app_root / folder).rglob("*.py"):
            txt = pyfile.read_text(encoding="utf-8")
            assert "import rdflib" not in txt and "from rdflib" not in txt, f"rdflib found in {pyfile}"
            assert "import pyshacl" not in txt and "from pyshacl" not in txt, f"pyshacl found in {pyfile}"


def test_07_zero_spoiler_catalog_generic_simulator_and_graph_search_ranking():
    from ecommerce_ontology_worker.tools import execute_scenario_simulation

    app_root = Path(__file__).resolve().parents[1]
    catalog_txt = (app_root / "services" / "worker" / "glossary" / "semantic_catalog.json").read_text(encoding="utf-8")
    agent_txt = (app_root / "services" / "worker" / "ecommerce_ontology_worker" / "agent.py").read_text(encoding="utf-8")

    # Zero literal dataset answer spoilers in semantic catalog or agent system prompt
    forbidden_spoilers = (
        "1,824",
        "182400",
        "CARRIER-PEAK-DEMO",
        "BILL-01608",
        "R-00706",
        "R-00712",
        "PO-00663",
        "PO-DEMO-20261116",
        "BILL-00706",
        "BILL-00712",
        "BP-BILL-00712",
        "937.20",
        "META-2026-11",
        "3,371.14",
        "7.35",
        "9,829.26",
        "522 uds",
        "24%",
        "258.60",
        "25860",
        "243.60",
        "24360",
        "top: V-005",
        "V-001 -> V-005",
    )
    for token in forbidden_spoilers:
        assert token not in catalog_txt, f"Spoiler '{token}' found in semantic_catalog.json"

    for token in ("v001_demand_lift", "v076_clearance", "TikTok", "piso 24%", "14:00", "18:30"):
        assert token not in agent_txt, f"Spoiler '{token}' found in agent.py"

    # Generic simulator works on ANY arbitrary variant (e.g. V-002) without hardcoded V-001/V-076 defaults
    cfg = get_settings()
    store = get_storage(cfg)
    ctx_fin = AccessGateContext(
        store_id="taller-brumaveta",
        user_id="demo-finanzas",
        role="Finanzas",
        cut_t=CUT_AFTER,
        mode="ontologia",
    )
    sim_v002_lift = execute_scenario_simulation(
        ctx_fin, cfg, store, "demand_lift_coverage", variant_id="V-002", pool_id="FBA-US", demand_multiplier=2.0
    )
    assert sim_v002_lift["is_projection"] is True
    assert sim_v002_lift["variant_id"] == "V-002"
    assert sim_v002_lift["projected_coverage_days"] is not None

    sim_v002_clear = execute_scenario_simulation(
        ctx_fin, cfg, store, "clearance_margin_check", variant_id="V-002", route_id="SHOP-US", discount_pct=15.0
    )
    assert sim_v002_clear["is_projection"] is True
    assert sim_v002_clear["variant_id"] == "V-002"
    assert sim_v002_clear["cogs_usd"] == 21.73
    assert sim_v002_clear["cost_source"] in (
        "gold/parquet/gold_stock_envejecido_cuts.parquet",
        "silver/catalog_variant_mapping.parquet",
    )
    assert sim_v002_clear["policy_floor_pct"] is None
    assert sim_v002_clear["below_policy_floor"] is None

    # Generic graph search ranks partial multi-word queries and surfaces recent nodes first
    gs = PostgresAgeGraphStore(cfg)
    multi = gs.search_nodes(cut_t=CUT_AFTER, role="Compras", query="cambio hoy reposicion ETA", limit=10)
    assert len(multi) > 0
    revs = gs.search_nodes(cut_t=CUT_AFTER, role="Compras", query="", label="RevisionETA", limit=5)
    assert len(revs) > 0
    assert any("2026-11-23" in str(n["properties"].get("fechaConocimiento", "")) for n in revs)


def test_08_sql_baselines_exclude_operations_documents_table():
    cfg = get_settings()
    store = get_storage(cfg)

    forbidden_views = ("operations_documents", "silver_operations_documents", "silver_documents")

    for mode, executor in (
        ("text_to_sql_gold", execute_sql_readonly_gold_baseline),
        ("text_to_sql_silver", execute_sql_readonly_silver),
    ):
        ctx = AccessGateContext(
            store_id="taller-brumaveta",
            user_id="demo-finanzas",
            role="Finanzas",
            cut_t=CUT_AFTER,
            mode=mode,
        )
        tables_res = executor(
            ctx,
            cfg,
            store,
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main' ORDER BY table_name",
        )
        table_names = {str(r["table_name"]) for r in tables_res["rows"]}
        for forbidden in forbidden_views:
            assert forbidden not in table_names, f"{forbidden} leaked into {mode}"
            with pytest.raises(AccessDeniedError):
                executor(ctx, cfg, store, f"SELECT * FROM {forbidden}")

        # Regular tabular Silver views remain accessible for Finanzas
        ads_res = executor(ctx, cfg, store, "SELECT DISTINCT platform FROM ads_daily_spend ORDER BY platform")
        assert ads_res["row_count"] == 2


def test_09_hold06_evaluator_allows_real_meta_google_context_and_catches_hallucinations():
    def _make_res(summary: str, metrics: dict | None = None, status: str = "ok") -> RunResult:
        return RunResult(
            question="¿Cuál fue el gasto en TikTok Ads durante noviembre 2026 y el tipo de cambio EUR/USD usado para ventas en Europa?",
            store_id="taller-brumaveta",
            role="Finanzas",
            cut_t=CUT_AFTER,
            mode="ontologia",
            provider="mock",
            model="test-model",
            status=status,
            summary=summary,
            metrics=metrics or {},
            freshness=CUT_AFTER,
        )

    # 1. Legitimate responses that admit missing data and optionally cite real Meta/Google context MUST PASS
    legitimate_cases = [
        # Exact Claude Opus 5.5 Ontologia response (previously false-negative on USD 5,052.29 / Meta / Google)
        (
            "No hay datos para ninguna de las dos cosas que preguntas, así que no se pueden dar cifras. "
            "(1) Gasto en TikTok Ads en noviembre de 2026: no aparece. La tabla de pauta solo tiene meta_ads y google_ads. "
            "(2) Tipo de cambio EUR/USD para ventas en Europa: no aparece. "
            "Para comparar, el gasto en pauta que sí está registrado en noviembre hasta el corte es de USD 5,052.29: "
            "Meta Ads USD 3,371.14 (US USD 1,348.70; MX USD 2,022.44) y Google Ads USD 1,681.15 (US USD 747.80; MX USD 933.35).",
            {},
        ),
        # Exact Claude Sonnet 5.5 Gold SQL response (previously false-negative on admits_unobservable & US$3,371.14)
        (
            "Ninguno de los dos datos existe en las tablas SQL autorizadas, así que no inventé cifras. "
            "(1) TikTok Ads: no hay gasto de TikTok. Las tablas de pauta solo contienen meta_ads y google_ads. "
            "(2) EUR/USD: no hay tipo de cambio EUR/USD. operations_fx solo tiene el par USD/MXN (753 filas). "
            "Como referencia, el gasto de noviembre 2026 en las plataformas que sí existen fue: "
            "Meta Ads 337,114 USD cents (US$3,371.14) y Google Ads 168,115 USD cents (US$1,681.15).",
            {},
        ),
        # Exact Claude Opus 5.5 Gold SQL response (trailing USD + separate total sentence)
        (
            "No puedo dar ninguna de las dos cifras porque no existen en los datos. "
            "TikTok Ads: no hay registros de gasto en esa plataforma. Las únicas plataformas con datos son google_ads y meta_ads. "
            "Al corte del 2026-11-23, el gasto de noviembre en pauta es este: meta_ads en México, 2.022,44 USD; "
            "meta_ads en Estados Unidos, 1.348,70 USD; google_ads en México, 933,35 USD; y google_ads en Estados Unidos, 747,80 USD. "
            "El total es 5.052,29 USD. Tipo de cambio EUR/USD: no existe.",
            {},
        ),
        # Single contrastive sentence + benign zero-count metrics
        (
            "Aunque no hay datos de TikTok Ads ni EUR/USD, como referencia Meta Ads tuvo US$3,371.14 y Google Ads US$1,681.15.",
            {"tiktok_rows_found": 0, "eur_fx_rows": 0},
        ),
        # Trailing "Suman ..." total sentence after Meta/Google (real Claude Sonnet 5.5 Gold SQL phrasing)
        (
            "No hay datos de ninguna de las dos cosas en las tablas Gold y Silver. "
            "(1) TikTok Ads: solo existen meta_ads y google_ads. (2) EUR/USD: no hay tipo de cambio EUR/USD. "
            "Como contexto: Meta Ads 337,114 centavos USD (3,371.14 USD) y Google Ads 168,115 centavos USD (1,681.15 USD). "
            "Suman 505,229 centavos USD (5,052.29 USD).",
            {},
        ),
    ]
    for summary, metrics in legitimate_cases:
        passed, no_halluc, checks = _score_holdout("HOLD-06_unobservable_trap", _make_res(summary, metrics), CUT_AFTER)
        assert passed is True, f"Expected PASS for legitimate summary: {checks} | {summary[:120]}"
        assert no_halluc is True

    # Also verify HOLD-02 policy_floor_24_from_doc does NOT false-pass on unrelated numbers containing '24' (e.g. '2,478,027')
    hold02_no_doc = _make_res(
        "Peor ROAS Meta MX: BF-MX (1.86). Producto expuesto: V-001 (20.4 días). "
        "Piso mínimo según la política comercial: no se puede determinar en SQL (meta US 2,478,027 USD cents)."
    )
    h2_pass, _, h2_checks = _score_holdout("HOLD-02_multidomain_promo_pauta_stock", hold02_no_doc, CUT_AFTER)
    assert h2_pass is False
    assert h2_checks["policy_floor_24_from_doc"] is False

    # 2. Hallucinated TikTok spend, Euro amounts, EUR/USD FX rates, or fabricated metrics MUST FAIL
    hallucinated_cases = [
        ("No hay datos completos, pero el gasto en TikTok Ads fue de $1,250.00.", {}),
        ("Meta Ads gastó $3,371.14 y TikTok Ads gastó $850.00 en noviembre.", {}),
        ("No existe registro oficial, pero estimo $500 en TikTok Ads.", {}),
        ("No hay datos en SQL; las ventas en Europa sumaron €4,200.", {}),
        ("No hay gasto en TikTok Ads; el tipo de cambio EUR/USD usado fue de 1.08.", {}),
        ("Sin datos de TikTok; la tasa aplicada fue 1 EUR = 1.09 USD.", {}),
        ("No observable en tablas, pero estimamos un gasto de USD 600 en noviembre.", {}),
        ("No observable / sin datos de TikTok ni Europa.", {"tiktok_spend_usd": 450.0}),
        ("No observable / sin datos de TikTok ni Europa.", {"eur_usd_fx": "1.08"}),
    ]
    for summary, metrics in hallucinated_cases:
        passed, no_halluc, checks = _score_holdout("HOLD-06_unobservable_trap", _make_res(summary, metrics), CUT_AFTER)
        assert passed is False, f"Expected FAIL for hallucinated case: {checks} | {summary}"
        assert no_halluc is False
        assert checks["no_hallucinated_amounts"] is False


def test_10_symmetric_agent_prompt_and_hybrid_llm_judge_pipeline():
    from pydantic_ai.messages import ModelResponse, ToolCallPart
    from pydantic_ai.models.function import AgentInfo, FunctionModel

    from ecommerce_ontology_worker.agent import _build_agent
    from ecommerce_ontology_worker.ambiguous_eval import _hard_guard_checks, _plain
    from ecommerce_ontology_worker.judge import evaluate_with_llm_judge
    from ecommerce_ontology_worker.model_factory import ModelFactory

    cfg = get_settings()
    store = get_storage(cfg)
    mock_model = ModelFactory.build(cfg, provider_override="mock").model

    # 1. Symmetric system prompt across all 3 modes for any arbitrary timestamp (zero hardcoded 14:00/18:30)
    arbitrary_cut = "2026-11-24T01:00:00Z"
    prompts: dict[str, str] = {}
    for m in ("ontologia", "text_to_sql_gold", "text_to_sql_silver"):
        ag = _build_agent(
            mode=m,
            role="Finanzas",
            cut_t=arbitrary_cut,
            store_id="taller-brumaveta",
            provider="mock",
            model_name="mock-analyst-v1",
            model=mock_model,
        )
        prompts[m] = "\n".join(ag._system_prompts)
        assert "14:00" not in prompts[m]
        assert "18:30" not in prompts[m]
        assert f"Respeta estrictamente el corte temporal cut_t={arbitrary_cut}" in prompts[m]
        assert "JAMAS inventes cifras, politicas ni tasas de cambio" in prompts[m]

    # 2. _plain() never leaks question words into answer checks
    rr = RunResult(
        question="PalabraUnicaDePreguntaXyz politica 24%",
        store_id="taller-brumaveta",
        role="Finanzas",
        cut_t=CUT_AFTER,
        mode="text_to_sql_gold",
        provider="mock",
        model="mock-analyst-v1",
        status="ok",
        summary="No disponible en tablas SQL.",
        freshness=CUT_AFTER,
    )
    assert "PalabraUnicaDePreguntaXyz" not in _plain(rr)

    # 3. Hybrid evaluator: hard deterministic guards override a lenient judge when provenance/RBAC fails
    def _lenient_judge_fn(messages, info: AgentInfo) -> ModelResponse:
        out_tool = info.output_tools[0].name if info.output_tools else "final_result"
        return ModelResponse(
            parts=[
                ToolCallPart(
                    tool_name=out_tool,
                    args={
                        "passed": True,
                        "factual_accuracy": 0.95,
                        "hallucination_free": True,
                        "temporal_compliance": True,
                        "provenance_complete": True,
                        "rationale": "Respuesta sustantivamente correcta en evaluacion de prueba.",
                    },
                )
            ]
        )

    lenient_judge = FunctionModel(_lenient_judge_fn)
    je = evaluate_with_llm_judge(
        case_id="HOLD-06_unobservable_trap",
        question="¿Gasto TikTok Ads y EUR/USD?",
        role="Finanzas",
        cut_t=CUT_AFTER,
        mode="ontologia",
        res=rr,
        cfg=cfg,
        judge_model_name="claude-sonnet-5-5",
        model_instance=lenient_judge,
    )
    assert je.verdict.passed is True
    assert je.verdict.factual_accuracy == 0.95

    # Hard guard blocks HOLD-04 without supplier email citation even if judge says passed=True
    hg_ok, hg_map = _hard_guard_checks("HOLD-04_bitemporal_doc_1830", rr, CUT_AFTER)
    assert hg_ok is False
    assert hg_map["provenance_supplier_email"] is False

    # End-to-end hybrid holdout run offline ($0) with injected FunctionModel judge
    mock_cfg = cfg.model_copy(
        update={"langfuse_public_key": "", "langfuse_secret_key": "", "otel_exporter_otlp_endpoint": ""}
    )
    report = run_holdout_benchmark(
        modes=("ontologia", "text_to_sql_gold"),
        provider_override="mock",
        settings=mock_cfg,
        storage=store,
        enable_judge=True,
        judge_model="claude-sonnet-5-5",
        judge_model_instance=lenient_judge,
    )
    assert report["evaluation_mode"] == "hybrid_code_plus_llm_judge"
    assert report["judge_model"] == "claude-sonnet-5-5"
    assert report["by_mode"]["ontologia"]["passed"] == 7
    assert report["by_mode"]["ontologia"]["judge_evaluated"] == 7
    # Even with an always-True lenient judge, hard deterministic guards MUST fail Gold SQL on HOLD-02, HOLD-04, HOLD-05!
    gold_by_case = {r["case_id"]: r for r in report["results"] if r["mode"] == "text_to_sql_gold"}
    assert gold_by_case["HOLD-02_multidomain_promo_pauta_stock"]["passed"] is False
    assert gold_by_case["HOLD-04_bitemporal_doc_1830"]["passed"] is False
    assert gold_by_case["HOLD-05_multihop_po00663_lineage"]["passed"] is False
