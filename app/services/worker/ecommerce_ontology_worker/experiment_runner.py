from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any, Literal

from ecommerce_ontology_core.db import get_conn
from ecommerce_ontology_core.models import VALID_MODES
from ecommerce_ontology_core.observability import ensure_langfuse_model_pricing, verify_langfuse_connection
from ecommerce_ontology_core.settings import Settings, get_settings
from ecommerce_ontology_core.storage import StoragePort, get_storage
from ecommerce_ontology_worker.ambiguous_eval import (
    DEFAULT_THREE_WAY_MODES,
    run_ambiguous_founder_benchmark,
    run_holdout_benchmark,
)
from ecommerce_ontology_worker.eval_gate import run_evaluation_gate_full

ExperimentSuite = Literal["ambiguous", "holdout", "canonical", "all"]


def resolve_provider_and_model(
    cfg: Settings,
    provider_override: str | None = None,
    model_override: str | None = None,
) -> tuple[str, str]:
    """Resolve effective (provider, model) using the same precedence as ModelFactory."""
    provider = (provider_override or cfg.llm_provider or "mock").strip().lower()
    if model_override:
        model = model_override.strip()
    elif provider == "anthropic":
        model = cfg.anthropic_model
    elif provider == "gemini":
        model = cfg.gemini_model
    elif provider == "azure_foundry":
        model = cfg.azure_foundry_deployment
    elif provider == "vertex":
        model = cfg.vertex_model
    elif provider == "vercel":
        model = cfg.vercel_ai_gateway_model
    else:
        model = cfg.llm_model
    return provider, model


def missing_provider_credentials(cfg: Settings, provider: str) -> list[str]:
    """Return list of missing required .env variable names for a real LLM provider."""
    p = provider.strip().lower()
    missing: list[str] = []
    if p == "anthropic":
        if not cfg.anthropic_api_key.strip():
            missing.append("ANTHROPIC_API_KEY")
    elif p == "gemini":
        if not cfg.gemini_api_key.strip():
            missing.append("GEMINI_API_KEY")
    elif p == "azure_foundry":
        if not cfg.azure_foundry_endpoint.strip():
            missing.append("AZURE_FOUNDRY_ENDPOINT")
        if not cfg.azure_foundry_api_key.strip():
            missing.append("AZURE_FOUNDRY_API_KEY")
        if not cfg.azure_foundry_deployment.strip():
            missing.append("AZURE_FOUNDRY_DEPLOYMENT")
    elif p == "vertex":
        if not cfg.vertex_project_id.strip():
            missing.append("VERTEX_PROJECT_ID")
    elif p == "vercel":
        if not cfg.vercel_ai_gateway_api_key.strip():
            missing.append("VERCEL_AI_GATEWAY_API_KEY")
    return missing


def parse_modes_arg(modes_arg: str | tuple[str, ...] | None, legacy_mode: str = "both") -> tuple[str, ...]:
    """Parse --modes CSV (or legacy --mode) into a validated tuple of AgentMode values."""
    if modes_arg is not None:
        raw_list = list(modes_arg) if isinstance(modes_arg, (tuple, list)) else [x.strip() for x in str(modes_arg).split(",") if x.strip()]
    else:
        m = (legacy_mode or "both").strip().lower()
        if m in ("both", "all", "three_way", "3way"):
            raw_list = list(DEFAULT_THREE_WAY_MODES)
        else:
            raw_list = [x.strip() for x in m.split(",") if x.strip()]

    validated: list[str] = []
    for item in raw_list:
        if item not in VALID_MODES:
            raise RuntimeError(f"Modo invalido '{item}'. Permitidos: {', '.join(VALID_MODES)}")
        if item not in validated:
            validated.append(item)
    return tuple(validated) if validated else DEFAULT_THREE_WAY_MODES


def run_doctor(
    settings: Settings | None = None,
    *,
    provider_override: str | None = None,
    model_override: str | None = None,
    check_langfuse: bool = True,
) -> dict[str, Any]:
    """Run deterministic environment, Apache AGE, data, LLM, and Langfuse diagnostics."""
    cfg = settings or get_settings()
    provider, model = resolve_provider_and_model(cfg, provider_override, model_override)
    missing_creds = missing_provider_credentials(cfg, provider)

    checks: dict[str, Any] = {}
    warnings: list[str] = []

    py_ok = sys.version_info >= (3, 12)
    checks["python"] = {
        "ok": py_ok,
        "version": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
    }

    zip_path = cfg.resolve_dataset_zip()
    checks["dataset_zip"] = {
        "ok": zip_path.exists(),
        "path": str(zip_path),
    }
    if not zip_path.exists():
        warnings.append(f"No se encontró el dataset fuente en {zip_path}")

    pg_ok = False
    age_version = None
    graphs_count = 0
    validations_passed = 0
    gold_count = 0
    pg_error = None
    try:
        with get_conn(cfg) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                pg_ok = True
                try:
                    cur.execute("SELECT extversion FROM pg_extension WHERE extname = 'age'")
                    age_row = cur.fetchone()
                    age_version = age_row["extversion"] if age_row else None
                except Exception:
                    age_version = None
                try:
                    cur.execute("SELECT COUNT(*) AS n FROM ontology.graph_versions WHERE validation_conforms = TRUE")
                    graphs_count = int((cur.fetchone() or {}).get("n", 0))
                    cur.execute("SELECT COUNT(DISTINCT cut_t) AS n FROM ontology.graph_validations WHERE conforms = TRUE")
                    validations_passed = int((cur.fetchone() or {}).get("n", 0))
                    cur.execute("SELECT COUNT(*) AS n FROM catalog.published_datasets WHERE layer = 'gold'")
                    gold_count = int((cur.fetchone() or {}).get("n", 0))
                except Exception:
                    graphs_count = 0
                    validations_passed = 0
                    gold_count = 0
    except Exception as exc:
        pg_error = str(exc)[:240]
        warnings.append(f"PostgreSQL no responde ({pg_error}). Levanta los contenedores con scripts/bootstrap.ps1.")

    if pg_ok and not age_version:
        warnings.append("Extensión Apache AGE no está instalada en PostgreSQL. Verifica imagen apache/age y run-all.")

    pipeline_ready = pg_ok and bool(age_version) and graphs_count >= 2 and validations_passed >= 2 and gold_count >= 10
    if pg_ok and not pipeline_ready:
        warnings.append("PostgreSQL está activo pero el pipeline/AGE no está poblado. Ejecuta: uv run python -m ecommerce_ontology_pipeline.cli run-all")

    checks["postgres"] = {
        "ok": pg_ok,
        "age_version": age_version,
        "graphs_published": graphs_count,
        "graph_validations_passed": validations_passed,
        "gold_datasets_published": gold_count,
        "pipeline_ready": pipeline_ready,
        "error": pg_error,
    }

    storage_ok = False
    storage_error = None
    try:
        store = get_storage(cfg)
        bronze_paths = store.list_paths("bronze")
        storage_ok = len(bronze_paths) > 0
        if not storage_ok:
            warnings.append("Storage conectado pero sin datos Bronze. Ejecuta run-all.")
    except Exception as exc:
        storage_error = str(exc)[:240]
        warnings.append(f"Storage ({cfg.storage_backend}) no responde ({storage_error}).")
    checks["storage"] = {
        "ok": storage_ok,
        "backend": cfg.storage_backend,
        "error": storage_error,
    }

    is_mock = provider == "mock"
    llm_ready = (not is_mock) and (len(missing_creds) == 0)
    if is_mock:
        warnings.append(
            "LLM_PROVIDER está en 'mock' ($0 offline). Para correr un experimento real pasa --provider anthropic|gemini|azure_foundry|vertex|vercel o configúralo en .env."
        )
    elif missing_creds:
        warnings.append(f"Faltan credenciales en .env para '{provider}': {', '.join(missing_creds)}")
    checks["llm"] = {
        "provider": provider,
        "model": model,
        "is_mock": is_mock,
        "ready_for_real_llm": llm_ready,
        "missing_credentials": missing_creds,
        "prompt_cache_ttl": cfg.anthropic_prompt_cache if provider in ("anthropic", "azure_foundry") else "",
        "agent_max_tokens": cfg.agent_max_tokens,
    }

    lf_info = verify_langfuse_connection(cfg) if check_langfuse else {"configured": False, "skipped": True}
    if check_langfuse and lf_info.get("configured") and not (lf_info.get("healthy") and lf_info.get("auth_ok")):
        warnings.append(
            f"Langfuse está configurado en {lf_info.get('host')} pero no responde o falló autenticación "
            f"(healthy={lf_info.get('healthy')}, auth_ok={lf_info.get('auth_ok')})."
        )
    checks["langfuse"] = lf_info

    infra_ok = py_ok and zip_path.exists() and pg_ok and pipeline_ready and storage_ok
    return {
        "ok": infra_ok,
        "ready_for_real_llm": infra_ok and llm_ready,
        "warnings": warnings,
        "checks": checks,
    }


def _slugify(text: str) -> str:
    clean = "".join(ch if ch.isalnum() or ch in ("-", "_") else "-" for ch in text.strip().lower())
    while "--" in clean:
        clean = clean.replace("--", "-")
    return clean.strip("-") or "run"


def _render_multi_mode_section(title: str, report: dict[str, Any]) -> list[str]:
    by_mode = report.get("by_mode") or {}
    modes = report.get("modes") or list(by_mode.keys())
    lines = [
        f"## {title}",
        "",
        "| Modo | PASS | Sin fuga temporal | Citas PROV-O | Tokens | Cache Hit % | Costo USD | Latencia media |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for m in modes:
        st = by_mode.get(m, {})
        bold = "**" if m == "ontologia" else ""
        hit = st.get("cache_hit_ratio", 0.0) * 100.0
        lines.append(
            f"| {bold}`{m}`{bold} | {bold}{st.get('passed', 0)}/{st.get('total', 0)} ({st.get('pass_rate_pct', 0.0):.1f}%){bold} | "
            f"{st.get('cut_leak_free_count', 0)}/{st.get('total', 0)} | {st.get('citations_verified_total', 0)} | "
            f"{st.get('tokens', 0):,} | {hit:.1f}% | {bold}\\${st.get('cost_usd', 0.0):.6f}{bold} | "
            f"{st.get('avg_latency_ms', 0.0) / 1000:.2f}s |"
        )
    tot_cost = report.get("total_estimated_cost_usd", 0.0)
    tot_no_cache = report.get("total_cost_without_cache_usd", tot_cost)
    tot_savings = report.get("total_cache_savings_usd", 0.0)
    tot_hit = report.get("total_cache_hit_ratio", 0.0) * 100.0
    lines.extend(
        [
            f"| **Total** | — | — | — | **{report.get('total_tokens', 0):,}** | **{tot_hit:.1f}%** | **\\${tot_cost:.6f}** (ahorro \\${tot_savings:.6f}) | — |",
            "",
        ]
    )
    if report.get("evaluation_mode") == "hybrid_code_plus_llm_judge":
        lines.extend(
            [
                f"- **Evaluación:** Híbrida (guardrails deterministas + LLM-as-a-Judge `{report.get('judge_model')}` en modo ligero, costo juez `\\${report.get('total_judge_cost_usd', 0.0):.6f}` USD)",
                "",
            ]
        )
    lines.extend(
        [
            "### Detalle por pregunta",
            "",
            "| Caso | Rol | Corte | Modo | Resultado | Código / Juez | Sin Fuga | Citas | Tokens | Latencia | Costo USD |",
            "| :--- | :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
        ]
    )
    for r in report.get("results", []):
        status_lbl = "PASS" if r.get("passed") else "FAIL"
        leak_lbl = "OK" if r.get("cut_leak_free") else "LEAK"
        cut_short = str(r.get("cut_t", ""))[11:16]
        jp = r.get("judge_passed")
        code_judge_lbl = (
            f"{r['checks_passed']}/{r['checks_total']} · J:{'PASS' if jp else 'FAIL'}"
            if jp is not None
            else f"{r['checks_passed']}/{r['checks_total']}"
        )
        lines.append(
            f"| `{r['case_id']}` | {r['role']} | `{cut_short}` | `{r['mode']}` | **{status_lbl}** | "
            f"{code_judge_lbl} | {leak_lbl} | {r.get('citations_verified', 0)} | "
            f"{r['tokens_used']:,} | {r['latency_ms'] / 1000:.2f}s | \\${r['estimated_cost_usd']:.6f} |"
        )
    lines.append("")
    return lines


def render_experiment_markdown(payload: dict[str, Any]) -> str:
    """Render a concise executive Markdown summary for 3-way fair benchmark (ontologia vs text_to_sql_gold vs text_to_sql_silver)."""
    lines: list[str] = [
        f"# Reporte de Experimento v2 · Ecommerce Ontology ({payload['provider']} / `{payload['model']}`)",
        "",
        f"- **Fecha UTC:** {payload['generated_at_utc']}",
        f"- **Suite:** `{payload['suite']}`",
        f"- **Modos:** `{', '.join(payload.get('modes', []))}`",
        f"- **Proveedor / Modelo:** `{payload['provider']}` / `{payload['model']}`",
        f"- **Prompt Cache TTL:** `{payload.get('prompt_cache_ttl') or 'N/A'}`",
        f"- **Session ID (Langfuse):** `{payload['session_id']}`",
        f"- **Langfuse Host:** `{payload.get('langfuse_host') or 'desactivado'}`",
        "",
    ]

    amb = payload.get("ambiguous")
    if isinstance(amb, dict):
        lines.extend(
            _render_multi_mode_section(
                "1. Batería de Preguntas Ambiguas Estilo Fundador (Comparativa 3 Vías)",
                amb,
            )
        )

    hold = payload.get("holdout")
    if isinstance(hold, dict):
        lines.extend(
            _render_multi_mode_section(
                "2. Batería Holdout (Preguntas Nuevas / Generalización · Comparativa 3 Vías)",
                hold,
            )
        )

    can = payload.get("canonical")
    if isinstance(can, dict):
        tot_hit = can.get("total_cache_hit_ratio", 0.0) * 100.0
        tot_cost = can["total_estimated_cost_usd"]
        tot_no_cache = can.get("total_cost_without_cache_usd", tot_cost)
        tot_savings = can.get("total_cache_savings_usd", 0.0)
        lines.extend(
            [
                "## 3. Batería Canónica (8 Casos de Control + 16 Preguntas de Negocio)",
                "",
                f"- **Casos de control (`ontologia`):** **{can['control_cases_passed']}/{can['control_cases_total']} PASS** ({can['ontologia_control_tokens_used']:,} tok · \\${can['ontologia_control_cost_usd']:.6f} USD)",
                f"- **Casos de control (`text_to_sql`):** **{can['baseline_control_cases_passed']}/{can['baseline_control_cases_total']} PASS** ({can['baseline_control_tokens_used']:,} tok · \\${can['baseline_control_cost_usd']:.6f} USD)",
                f"- **16 Preguntas abiertas (`Q01`–`Q16`):** **{can['questions_16_ok']}/{can['questions_16_total']} OK** ({can['questions_16_tokens_used']:,} tok · \\${can['questions_16_cost_usd']:.6f} USD)",
                f"- **Prompt Caching total:** `cache_read={can.get('total_cache_read_tokens', 0):,}`, `cache_write={can.get('total_cache_write_tokens', 0):,}`, hit ratio **{tot_hit:.1f}%**, costo real **\\${tot_cost:.6f}** vs. sin caché \\${tot_no_cache:.6f} (**ahorro \\${tot_savings:.6f} USD**).",
                "",
            ]
        )

    lines.extend(
        [
            "---",
            "Generado automáticamente por `ecommerce_ontology_worker.cli run-experiment` (v2: PostgreSQL + Apache AGE + Primitivas Genéricas).",
        ]
    )
    return "\n".join(lines) + "\n"


def run_unified_experiment(
    *,
    suite: ExperimentSuite = "ambiguous",
    mode: str = "both",
    modes: str | tuple[str, ...] | None = None,
    provider_override: str | None = None,
    model_override: str | None = None,
    allow_mock: bool = False,
    check_langfuse: bool = True,
    session_id: str | None = None,
    max_tokens: int | None = None,
    out_dir: str | Path | None = None,
    prefix: str | None = None,
    enable_judge: bool | None = None,
    judge_model: str = "claude-sonnet-5-5",
    settings: Settings | None = None,
    storage: StoragePort | None = None,
) -> dict[str, Any]:
    """Execute a complete, guardrailed 3-way experiment and write JSON + Markdown summary reports."""
    cfg = settings or get_settings()
    provider, model = resolve_provider_and_model(cfg, provider_override, model_override)

    if provider == "mock" and not allow_mock:
        raise RuntimeError(
            "Bloqueado por seguridad: LLM_PROVIDER efectivo es 'mock'. "
            "Para correr un experimento con LLM real pasa --provider anthropic|gemini|azure_foundry|vertex|vercel "
            "(con su API key en app/.env), o agrega --allow-mock si buscas una prueba offline sin costo."
        )

    missing = missing_provider_credentials(cfg, provider)
    if missing:
        raise RuntimeError(
            f"Faltan credenciales en app/.env para el proveedor '{provider}': {', '.join(missing)}"
        )

    diag = run_doctor(
        cfg,
        provider_override=provider,
        model_override=model,
        check_langfuse=check_langfuse,
    )
    if not diag["ok"]:
        raise RuntimeError(
            "El entorno local no está listo para correr el experimento. Diagnóstico: "
            + " | ".join(diag["warnings"])
        )
    lf_check = diag["checks"].get("langfuse", {})
    if check_langfuse and lf_check.get("configured") and not (lf_check.get("healthy") and lf_check.get("auth_ok")):
        raise RuntimeError(
            f"Langfuse está configurado en {lf_check.get('host')} pero falló el chequeo de salud/autenticación "
            f"(healthy={lf_check.get('healthy')}, auth_ok={lf_check.get('auth_ok')}). "
            "Verifica que Langfuse v4 esté arriba o pasa --no-langfuse-check si deseas correr sin observabilidad."
        )
    if check_langfuse and lf_check.get("configured") and lf_check.get("healthy") and lf_check.get("auth_ok"):
        ensure_langfuse_model_pricing(cfg)

    resolved_modes = parse_modes_arg(modes, legacy_mode=mode)
    store = storage or get_storage(cfg)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    exp_session = session_id or f"exp-brumaveta-{_slugify(provider)}-{_slugify(model)}-{suite}-{stamp}"

    amb_report: dict[str, Any] | None = None
    hold_report: dict[str, Any] | None = None
    can_report: dict[str, Any] | None = None

    if suite in ("ambiguous", "all"):
        amb_report = run_ambiguous_founder_benchmark(
            modes=resolved_modes,
            provider_override=provider,
            model_override=model,
            settings=cfg,
            storage=store,
            session_id=exp_session,
            max_tokens=max_tokens,
            enable_judge=enable_judge,
            judge_model=judge_model,
        )

    if suite in ("holdout", "all"):
        hold_report = run_holdout_benchmark(
            modes=resolved_modes,
            provider_override=provider,
            model_override=model,
            settings=cfg,
            storage=store,
            session_id=exp_session,
            max_tokens=max_tokens,
            enable_judge=enable_judge,
            judge_model=judge_model,
        )

    if suite in ("canonical", "all"):
        can_report = run_evaluation_gate_full(
            provider_override=provider,
            model_override=model,
            settings=cfg,
            storage=store,
            include_text_to_sql_all_controls=True,
            run_q16=True,
            session_id=exp_session,
            max_tokens=max_tokens,
        )

    reports = [r for r in (amb_report, hold_report) if isinstance(r, dict)]
    total_cost = round(
        sum(r["total_estimated_cost_usd"] for r in reports)
        + (can_report["total_estimated_cost_usd"] if can_report else 0.0),
        6,
    )
    total_no_cache = round(
        sum(r.get("total_cost_without_cache_usd", 0.0) for r in reports)
        + (can_report.get("total_cost_without_cache_usd", 0.0) if can_report else 0.0),
        6,
    )
    total_tokens = sum(r["total_tokens"] for r in reports) + (
        can_report["total_tokens_used"] if can_report else 0
    )
    total_cr = sum(r.get("total_cache_read_tokens", 0) for r in reports) + (
        can_report.get("total_cache_read_tokens", 0) if can_report else 0
    )
    total_cw = sum(r.get("total_cache_write_tokens", 0) for r in reports) + (
        can_report.get("total_cache_write_tokens", 0) if can_report else 0
    )

    payload: dict[str, Any] = {
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "session_id": exp_session,
        "suite": suite,
        "modes": list(resolved_modes),
        "provider": provider,
        "model": model,
        "prompt_cache_ttl": cfg.anthropic_prompt_cache if provider in ("anthropic", "azure_foundry") else "",
        "langfuse_host": cfg.langfuse_host if lf_check.get("configured") else None,
        "total_tokens": total_tokens,
        "total_cache_read_tokens": total_cr,
        "total_cache_write_tokens": total_cw,
        "total_estimated_cost_usd": total_cost,
        "total_cost_without_cache_usd": total_no_cache,
        "total_cache_savings_usd": round(total_no_cache - total_cost, 6),
        "total_judge_cost_usd": round(sum(float(r.get("total_judge_cost_usd", 0.0)) for r in reports), 6),
        "judge_model": next((r.get("judge_model", "") for r in reports if r.get("judge_model")), ""),
        "ambiguous": amb_report,
        "holdout": hold_report,
        "canonical": can_report,
    }

    target_dir = Path(out_dir) if out_dir else Path(".cache/experiments") / f"{stamp}-{_slugify(provider)}-{_slugify(model)}"
    target_dir.mkdir(parents=True, exist_ok=True)
    file_prefix = prefix or f"exp-{_slugify(model)}-{suite}"
    json_path = target_dir / f"{file_prefix}.json"
    md_path = target_dir / f"{file_prefix}-resumen.md"

    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_experiment_markdown(payload), encoding="utf-8")

    payload["artifacts"] = {
        "json": str(json_path),
        "markdown": str(md_path),
    }
    return payload
