from __future__ import annotations

from pathlib import Path

import pytest

from ecommerce_ontology_core.settings import Settings, get_settings
from ecommerce_ontology_worker.experiment_runner import (
    missing_provider_credentials,
    render_experiment_markdown,
    resolve_provider_and_model,
    run_doctor,
    run_unified_experiment,
)


def test_resolve_provider_and_missing_credentials():
    cfg = Settings(
        llm_provider="mock",
        llm_model="mock-analyst-v1",
        anthropic_api_key="",
        anthropic_model="claude-haiku-5-5",
        gemini_api_key="",
        gemini_model="gemini-4-hydrogen",
        azure_foundry_endpoint="",
        azure_foundry_api_key="",
        azure_foundry_deployment="claude-haiku-5-5",
    )
    assert resolve_provider_and_model(cfg) == ("mock", "mock-analyst-v1")
    assert resolve_provider_and_model(cfg, provider_override="anthropic") == ("anthropic", "claude-haiku-5-5")
    assert missing_provider_credentials(cfg, "mock") == []
    assert missing_provider_credentials(cfg, "anthropic") == ["ANTHROPIC_API_KEY"]
    assert missing_provider_credentials(cfg, "gemini") == ["GEMINI_API_KEY"]
    assert set(missing_provider_credentials(cfg, "azure_foundry")) == {
        "AZURE_FOUNDRY_ENDPOINT",
        "AZURE_FOUNDRY_API_KEY",
    }


def test_run_unified_experiment_blocks_accidental_mock_and_missing_keys(tmp_path: Path):
    cfg = Settings(
        llm_provider="mock",
        llm_model="mock-analyst-v1",
        anthropic_api_key="",
        langfuse_public_key="",
        langfuse_secret_key="",
    )
    with pytest.raises(RuntimeError, match="LLM_PROVIDER efectivo es 'mock'"):
        run_unified_experiment(
            suite="ambiguous",
            allow_mock=False,
            check_langfuse=False,
            out_dir=tmp_path,
            settings=cfg,
        )

    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
        run_unified_experiment(
            suite="ambiguous",
            provider_override="anthropic",
            allow_mock=False,
            check_langfuse=False,
            out_dir=tmp_path,
            settings=cfg,
        )


def test_doctor_age_and_3way_holdout_markdown_rendering(tmp_path: Path):
    diag = run_doctor(check_langfuse=False)
    assert diag["ok"] is True
    assert diag["checks"]["python"]["ok"] is True
    assert diag["checks"]["dataset_zip"]["ok"] is True
    assert diag["checks"]["postgres"]["age_version"] is not None
    assert diag["checks"]["postgres"]["graph_validations_passed"] >= 2
    assert diag["checks"]["postgres"]["pipeline_ready"] is True
    assert diag["checks"]["storage"]["ok"] is True

    mock_cfg = get_settings().model_copy(
        update={"langfuse_public_key": "", "langfuse_secret_key": "", "otel_exporter_otlp_endpoint": ""}
    )
    payload = run_unified_experiment(
        suite="holdout",
        modes="ontologia,text_to_sql_gold,text_to_sql_silver",
        provider_override="mock",
        allow_mock=True,
        check_langfuse=False,
        out_dir=tmp_path,
        prefix="smoke-holdout-3way",
        settings=mock_cfg,
    )
    assert payload["provider"] == "mock"
    assert payload["modes"] == ["ontologia", "text_to_sql_gold", "text_to_sql_silver"]
    assert Path(payload["artifacts"]["json"]).exists()
    assert Path(payload["artifacts"]["markdown"]).exists()
    md = render_experiment_markdown(payload)
    assert "Batería Holdout" in md
    assert "`ontologia`" in md
    assert "`text_to_sql_gold`" in md
    assert "`text_to_sql_silver`" in md
    assert "Cache Hit %" in md


def test_claude_5_5_pricing_and_langfuse_definitions():
    from decimal import Decimal
    from ecommerce_ontology_core.pricing import (
        estimate_run_cost_usd,
        langfuse_custom_model_definitions,
        lookup_model_detailed_pricing,
    )

    h = lookup_model_detailed_pricing("claude-haiku-5-5")
    assert (h.input_per_1m, h.output_per_1m, h.cache_write_5m_per_1m, h.cache_read_per_1m) == (
        Decimal("0.10"),
        Decimal("0.50"),
        Decimal("0.125"),
        Decimal("0.01"),
    )
    s = lookup_model_detailed_pricing("claude-sonnet-5-5")
    assert (s.input_per_1m, s.output_per_1m, s.cache_write_5m_per_1m, s.cache_read_per_1m) == (
        Decimal("2.00"),
        Decimal("10.00"),
        Decimal("2.50"),
        Decimal("0.10"),
    )
    o = lookup_model_detailed_pricing("claude-opus-5-5")
    assert (o.input_per_1m, o.output_per_1m, o.cache_write_5m_per_1m, o.cache_read_per_1m) == (
        Decimal("4.00"),
        Decimal("20.00"),
        Decimal("5.00"),
        Decimal("0.20"),
    )
    # 1M total input = 100k uncached + 200k cache_write + 700k cache_read; 100k output
    # Opus 5.5: 0.1*4 + 0.2*5 + 0.7*0.2 + 0.1*20 = 0.4 + 1.0 + 0.14 + 2.0 = $3.54
    assert estimate_run_cost_usd("claude-opus-5-5", 1_000_000, 100_000, cache_read_tokens=700_000, cache_write_tokens=200_000) == 3.54
    # Sonnet 5.5: half of Opus = $1.77
    assert estimate_run_cost_usd("claude-sonnet-5-5", 1_000_000, 100_000, cache_read_tokens=700_000, cache_write_tokens=200_000) == 1.77

    defs = {d["modelName"]: d for d in langfuse_custom_model_definitions()}
    assert set(defs.keys()) == {"claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"}
    for name, spec in defs.items():
        prices = spec["pricingTiers"][0]["prices"]
        assert prices["thinking_tokens"] == 0.0
        assert prices["input"] > 0 and prices["output"] > 0
        assert prices["input_cached_tokens"] > 0 and prices["input_cache_creation"] > 0
