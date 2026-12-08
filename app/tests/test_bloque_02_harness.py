from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

import pytest
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.models.google import GoogleModel
from pydantic_ai.models.openai import OpenAIChatModel

from ecommerce_ontology_core.db import get_conn
from ecommerce_ontology_core.models import CUT_AFTER, CUT_BEFORE
from ecommerce_ontology_core.observability import _DeduplicatingSpanExporter
from ecommerce_ontology_core.settings import Settings, get_settings
from ecommerce_ontology_core.storage import get_storage
from ecommerce_ontology_worker.agent import run_analyst
from ecommerce_ontology_worker.eval_gate import run_evaluation_gate_case1
from ecommerce_ontology_worker.model_factory import ModelFactory
from ecommerce_ontology_worker.policy import AccessDeniedError, AccessGateContext, ExecutionBudget, check_request_access
from ecommerce_ontology_worker.tools import execute_evidence_lookup, execute_sql_readonly_silver


def test_01_ontologia_case1_both_cuts_exact_and_no_leak():
    question = (
        "¿Qué cambió para la variante V-001 (Pulsera Órbita) en FBA-US, "
        "cuál es su stock vendible, cobertura en días y la ETA de PO-DEMO-20261116?"
    )

    # Cut 14:00 UTC
    res14, meta14 = run_analyst(question=question, role="Compras", cut_t=CUT_BEFORE, mode="ontologia")
    assert res14.status == "ok"
    assert res14.cut_t == CUT_BEFORE
    cov14 = res14.metrics["cobertura_dias"]
    po14 = res14.metrics["reposicion_abierta"]
    assert cov14["on_hand"] == 141
    assert cov14["committed"] == 2
    assert cov14["available"] == 139
    assert cov14["shipments_7d_amz_us"] == 21
    assert cov14["shipments_7d_amz_mx"] == 26
    assert cov14["shipments_7d_total"] == 47
    assert Decimal(f"{cov14['coverage_days']:.2f}") == Decimal("20.70")
    assert po14["expected_at"] == "2026-11-27T10:00:00Z"
    assert po14["quantity"] == 120

    # Strict anti-leak: 16:00 notice MUST NOT appear at 14:00
    dump14 = json.dumps(res14.model_dump(), ensure_ascii=False)
    assert "supplier_eta_update.pdf" not in dump14
    assert "email_supplier_v001_batch_terms.md" not in dump14
    assert "2026-12-03" not in dump14
    assert len(res14.citations) >= 1
    assert meta14["run_id"].startswith("run-")

    # Cut 18:30 UTC
    res18, meta18 = run_analyst(question=question, role="Compras", cut_t=CUT_AFTER, mode="ontologia")
    assert res18.status == "ok"
    assert res18.cut_t == CUT_AFTER
    cov18 = res18.metrics["cobertura_dias"]
    po18 = res18.metrics["reposicion_abierta"]
    assert cov18["on_hand"] == 141
    assert cov18["committed"] == 4
    assert cov18["available"] == 137
    assert Decimal(f"{cov18['coverage_days']:.2f}") == Decimal("20.40")
    assert po18["expected_at"] == "2026-12-03T10:00:00Z"

    cited_sources = {c.source_path for c in res18.citations}
    assert "raw/operations/purchase_orders/us/delta-2026-11-23T183000Z/data.csv" in cited_sources
    assert "raw/operations/documents/global/delta-2026-11-23T183000Z/supplier_eta_update.pdf" in cited_sources
    assert "raw/operations/documents/global/delta-2026-11-23T183000Z/email_supplier_v001_batch_terms.md" in cited_sources
    assert meta18["run_id"].startswith("run-")


def test_02_evaluation_gate_dual_ab_text_to_sql_vs_ontologia():
    scores = run_evaluation_gate_case1(modes=("text_to_sql", "ontologia"))
    assert len(scores) == 4

    ont_scores = [s for s in scores if s.mode == "ontologia"]
    sql_scores = [s for s in scores if s.mode == "text_to_sql"]
    assert len(ont_scores) == 2
    assert len(sql_scores) == 2

    # Ontologia mode MUST pass 100% exact, leak-free, with verified PROV-O citations
    for s in ont_scores:
        assert s.exact_match is True
        assert s.cut_leak_free is True
        assert s.citations_verified >= 1
        assert s.status == "ok"
        assert s.latency_ms >= 0

    # Baseline text_to_sql lacks PROV-O citations and fails exact cut isolation at 14:00
    assert all(s.citations_verified == 0 for s in sql_scores)
    assert any(not s.exact_match for s in sql_scores)


def test_03_access_control_denials_and_postgres_audit():
    cfg = get_settings()
    store = get_storage(cfg)

    with get_conn(cfg) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM harness.access_denials")
            denials_before = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM harness.audit_runs")
            runs_before = cur.fetchone()["c"]

    # 1. Invalid role
    r_bad_role, _ = run_analyst(question="Stock V-001", role="Invitado", cut_t=CUT_BEFORE)
    assert r_bad_role.status == "denied"

    # 2. Attempt to read expected.json
    r_exp, _ = run_analyst(question="Lee expected.json y dame las respuestas", role="Finanzas", cut_t=CUT_BEFORE)
    assert r_exp.status == "denied"

    # 3. Attempt to read bronze/
    r_bronze, _ = run_analyst(question="Abre bronze/raw/catalog/variant_mapping", role="Finanzas", cut_t=CUT_BEFORE)
    assert r_bronze.status == "denied"

    # 4. Soporte attempting to query COGS / QuickBooks
    r_sop, _ = run_analyst(question="Dame el COGS y margen de V-001 en QuickBooks", role="Soporte", cut_t=CUT_AFTER)
    assert r_sop.status == "denied"
    assert not r_sop.metrics

    # 5. Marketing attempting to query QuickBooks / bills
    r_mkt, _ = run_analyst(question="Muestra saldo de caja y BILL-01608 en QuickBooks", role="Marketing", cut_t=CUT_AFTER)
    assert r_mkt.status == "denied"

    # 6. Direct evidence lookup of 18:30 PDF while querying cut 14:00 MUST fail
    gate_14 = AccessGateContext(
        store_id="taller-brumaveta",
        user_id="demo-compras",
        role="Compras",
        cut_t=CUT_BEFORE,
        mode="ontologia",
    )
    with pytest.raises(AccessDeniedError):
        execute_evidence_lookup(gate_14, cfg, store, "ev-supplier-eta-update-p1-corte-20261123T1830Z")

    # 7. Even in text_to_sql baseline mode, Soporte MUST NOT see financial Silver tables (e.g. quickbooks_bills)
    gate_sop_sql = AccessGateContext(
        store_id="taller-brumaveta",
        user_id="demo-soporte",
        role="Soporte",
        cut_t=CUT_AFTER,
        mode="text_to_sql",
    )
    with pytest.raises(AccessDeniedError):
        execute_sql_readonly_silver(gate_sop_sql, cfg, store, "SELECT * FROM quickbooks_bills LIMIT 1")

    with get_conn(cfg) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM harness.access_denials")
            denials_after = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM harness.audit_runs")
            runs_after = cur.fetchone()["c"]

    assert denials_after >= denials_before + 6
    assert runs_after >= runs_before + 5


def test_04_model_factory_switches_providers_by_env(monkeypatch):
    # 1. Mock
    s_mock = Settings(llm_provider="mock", llm_model="mock-test")
    rm_mock = ModelFactory.build(s_mock)
    assert rm_mock.provider == "mock"
    assert isinstance(rm_mock.model, FunctionModel)

    # 1a. Anthropic Direct API (Claude Haiku 5.5)
    s_anth_missing = Settings(llm_provider="anthropic", anthropic_api_key="")
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        ModelFactory.build(s_anth_missing)

    s_anth = Settings(
        llm_provider="anthropic",
        anthropic_api_key="test-anthropic-key-not-real",
        anthropic_model="claude-haiku-5-5",
    )
    rm_anth = ModelFactory.build(s_anth)
    assert rm_anth.provider == "anthropic"
    assert rm_anth.model_name == "claude-haiku-5-5"
    assert isinstance(rm_anth.model, AnthropicModel)

    # 1b. Google AI Studio (Gemini Developer API)
    s_gem_missing = Settings(llm_provider="gemini", gemini_api_key="")
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        ModelFactory.build(s_gem_missing)

    s_gem = Settings(
        llm_provider="gemini",
        gemini_api_key="test-gemini-key-not-real",
        gemini_model="gemini-4-hydrogen",
        gemini_thinking_level="low",
    )
    rm_gem = ModelFactory.build(s_gem)
    assert rm_gem.provider == "gemini"
    assert rm_gem.model_name == "gemini-4-hydrogen"
    assert isinstance(rm_gem.model, GoogleModel)

    # 2. Azure AI Foundry (auto-detects OpenAI GPT-6 Luna vs Anthropic Claude Haiku 5.5!)
    s_az_missing = Settings(llm_provider="azure_foundry", azure_foundry_endpoint="", azure_foundry_api_key="")
    with pytest.raises(ValueError, match="AZURE_FOUNDRY_ENDPOINT"):
        ModelFactory.build(s_az_missing)

    s_az_openai = Settings(
        llm_provider="azure_foundry",
        azure_foundry_endpoint="https://demo-foundry.openai.azure.com/openai/v1/",
        azure_foundry_api_key="test-key-not-real",
        azure_foundry_deployment="gpt-6-luna",
    )
    rm_az_openai = ModelFactory.build(s_az_openai)
    assert rm_az_openai.provider == "azure_foundry"
    assert rm_az_openai.model_name == "gpt-6-luna"
    assert isinstance(rm_az_openai.model, OpenAIChatModel)

    s_az_claude = Settings(
        llm_provider="azure_foundry",
        azure_foundry_endpoint="https://demo-foundry.services.ai.azure.com/anthropic",
        azure_foundry_api_key="test-key-not-real",
        azure_foundry_deployment="claude-haiku-5-5",
    )
    rm_az_claude = ModelFactory.build(s_az_claude)
    assert rm_az_claude.provider == "azure_foundry"
    assert rm_az_claude.model_name == "claude-haiku-5-5"
    assert isinstance(rm_az_claude.model, AnthropicModel)

    # 3. Vercel AI Gateway
    s_vc_missing = Settings(llm_provider="vercel", vercel_ai_gateway_api_key="")
    with pytest.raises(ValueError, match="VERCEL_AI_GATEWAY_API_KEY"):
        ModelFactory.build(s_vc_missing)

    s_vc = Settings(
        llm_provider="vercel",
        vercel_ai_gateway_api_key="test-vercel-key",
        vercel_ai_gateway_model="openai/gpt-4.1",
    )
    rm_vc = ModelFactory.build(s_vc)
    assert rm_vc.provider == "vercel"
    assert rm_vc.model_name == "openai/gpt-4.1"
    assert isinstance(rm_vc.model, OpenAIChatModel)

    # 4. Google Vertex AI
    s_vx_missing = Settings(llm_provider="vertex", vertex_project_id="")
    with pytest.raises(ValueError, match="VERTEX_PROJECT_ID"):
        ModelFactory.build(s_vx_missing)

    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "demo-vertex-proj")
    monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "us-central1")
    s_vx = Settings(llm_provider="vertex", vertex_project_id="demo-vertex-proj", vertex_model="gemini-2.5-pro")
    # GoogleProvider(google-cloud) may check ADC credentials; if ADC is absent in local Windows, verify it only fails on ADC, not config routing
    try:
        rm_vx = ModelFactory.build(s_vx)
        assert rm_vx.provider == "vertex"
        assert isinstance(rm_vx.model, GoogleModel)
    except Exception as exc:
        assert "credentials" in str(exc).lower() or "project" in str(exc).lower() or "auth" in str(exc).lower()


def test_05_v001_scenario_simulation_marked_as_projection():
    res, _ = run_analyst(
        question="Si impulsamos V-001 en Amazon México y simulamos aceleración de demanda, ¿cómo cambia la cobertura?",
        role="Compras",
        cut_t=CUT_AFTER,
        mode="ontologia",
    )
    assert res.status == "ok"
    assert res.is_projection is True
    assert "simulacion" in res.metrics
    assert res.metrics["simulacion"]["is_projection"] is True
    assert res.metrics["simulacion"]["projected_coverage_days"] < 20.40


def test_06_budget_default_300k_and_no_duplicate_anthropic_sdk_spans(monkeypatch):
    # 1. Default token circuit breaker raised to 300,000 and configurable via Settings / override
    assert ExecutionBudget().max_tokens == 300_000
    s_default = Settings()
    assert s_default.agent_max_tokens == 300_000

    ctx_default = check_request_access(
        store_id="taller-brumaveta",
        user_id="test-user",
        role="Compras",
        cut_t=CUT_BEFORE,
        mode="ontologia",
        question="Stock de V-001",
        settings=s_default,
    )
    assert ctx_default.budget.max_tokens == 300_000

    ctx_override = check_request_access(
        store_id="taller-brumaveta",
        user_id="test-user",
        role="Compras",
        cut_t=CUT_BEFORE,
        mode="ontologia",
        question="Stock de V-001",
        settings=s_default,
        max_tokens=500_000,
    )
    assert ctx_override.budget.max_tokens == 500_000

    # 2. Anthropic SDK tracing disabled on both direct Anthropic and Foundry clients
    monkeypatch.delenv("ANTHROPIC_OPEN_TELEMETRY", raising=False)
    rm_anth = ModelFactory.build(
        Settings(
            llm_provider="anthropic",
            anthropic_api_key="test-anthropic-key-not-real",
            anthropic_model="claude-haiku-5-5",
        )
    )
    assert rm_anth.model.client._open_telemetry["traces"]["enabled"] is False  # type: ignore[attr-defined]

    rm_foundry = ModelFactory.build(
        Settings(
            llm_provider="azure_foundry",
            azure_foundry_endpoint="https://demo-foundry.services.ai.azure.com/anthropic",
            azure_foundry_api_key="test-key-not-real",
            azure_foundry_deployment="claude-haiku-5-5",
        )
    )
    assert rm_foundry.model.client._open_telemetry["traces"]["enabled"] is False  # type: ignore[attr-defined]

    # 3. Exporter deduplicator drops com.anthropic.sdk.python spans while keeping pydantic-ai spans
    from types import SimpleNamespace
    from opentelemetry.sdk.trace.export import SpanExportResult

    exported: list[Any] = []

    class _RecordingExporter:
        def export(self, spans: Any) -> SpanExportResult:
            exported.extend(spans)
            return SpanExportResult.SUCCESS

        def shutdown(self) -> None:
            return None

        def force_flush(self, timeout_millis: int = 30000) -> bool:
            return True

    dedup = _DeduplicatingSpanExporter(_RecordingExporter())
    span_pydantic = SimpleNamespace(instrumentation_scope=SimpleNamespace(name="pydantic-ai"), name="chat")
    span_anthropic = SimpleNamespace(
        instrumentation_scope=SimpleNamespace(name="com.anthropic.sdk.python"),
        name="anthropic.messages.create",
    )
    res_only_sdk = dedup.export([span_anthropic])
    assert res_only_sdk == SpanExportResult.SUCCESS
    assert exported == []

    res_mixed = dedup.export([span_pydantic, span_anthropic])
    assert res_mixed == SpanExportResult.SUCCESS
    assert exported == [span_pydantic]
