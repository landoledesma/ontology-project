from __future__ import annotations

import json
from pathlib import Path

import typer
from rich.console import Console

from ecommerce_ontology_core.models import CUT_BEFORE
from ecommerce_ontology_worker.agent import run_analyst
from ecommerce_ontology_worker.ambiguous_eval import (
    run_ambiguous_founder_benchmark,
    run_holdout_benchmark,
)
from ecommerce_ontology_worker.eval_gate import (
    eval_scores_to_json,
    render_eval_table,
    run_evaluation_gate_case1,
    run_evaluation_gate_full,
)
from ecommerce_ontology_worker.experiment_runner import (
    parse_modes_arg,
    run_doctor,
    run_unified_experiment,
)
from ecommerce_ontology_worker.queue_worker import run_worker_loop
from ecommerce_ontology_worker.repl import start_repl

app = typer.Typer(help="Ecommerce Ontology Data Analyst Agent Harness CLI (Pydantic AI · v2 Apache AGE)")


@app.command("ask")
def cmd_ask(
    question: str = typer.Argument(..., help="Pregunta de negocio"),
    role: str = typer.Option("Compras", help="Rol: Finanzas | Compras | Marketing | Soporte"),
    cut: str | None = typer.Option(None, "--cut", "--as-of", help="Opcional: auditoria temporal UTC as_of (omitir para estado vigente hoy)"),
    mode: str = typer.Option(
        "ontologia",
        help="Modo: ontologia | text_to_sql_gold | text_to_sql_silver | text_to_sql",
    ),
    provider: str | None = typer.Option(None, help="Proveedor LLM: mock | anthropic | gemini | azure_foundry | vertex | vercel"),
    model: str | None = typer.Option(None, help="Override de modelo"),
    max_tokens: int | None = typer.Option(None, "--max-tokens", help="Limite maximo de tokens por ejecucion (default 300000; 0 = sin limite)"),
) -> None:
    """Run a single question through the Data Analyst Agent harness (defaults to current SCD2 state; pass --as-of for time-travel audit)."""
    res, meta = run_analyst(
        question=question,
        role=role,
        cut_t=cut,
        mode=mode,
        provider_override=provider,
        model_override=model,
        max_tokens=max_tokens,
    )
    typer.echo(json.dumps({"result": res.model_dump(), "meta": meta}, ensure_ascii=False, indent=2))


@app.command("eval")
def cmd_eval(
    mode: str = typer.Option("both", help="both | ontologia | text_to_sql_gold | text_to_sql_silver | text_to_sql"),
    modes: str | None = typer.Option(None, "--modes", help="Lista CSV de modos (ej. ontologia,text_to_sql_gold,text_to_sql_silver)"),
    full: bool = typer.Option(False, "--full", help="Correr bateria completa de los 8 casos de control + 16 preguntas"),
    ambiguous: bool = typer.Option(False, "--ambiguous", help="Correr bateria de preguntas ambiguas estilo fundador"),
    holdout: bool = typer.Option(False, "--holdout", help="Correr bateria Holdout de preguntas nuevas (generalizacion 3 vias)"),
    ab_all: bool = typer.Option(False, "--ab-all", help="En --full, correr tambien baseline text_to_sql en los 8 casos de control"),
    skip_q16: bool = typer.Option(False, "--skip-q16", help="En --full, omitir las 16 preguntas abiertas y correr solo los 8 casos de control"),
    session_id: str | None = typer.Option(None, "--session-id", help="Session ID para agrupar trazas en Langfuse"),
    out: str | None = typer.Option(None, "--out", help="Guardar reporte JSON en archivo"),
    provider: str | None = typer.Option(None, help="Proveedor LLM override"),
    model: str | None = typer.Option(None, help="Modelo override"),
    max_tokens: int | None = typer.Option(None, "--max-tokens", help="Limite maximo de tokens por caso (default 300000; 0 = sin limite)"),
    json_out: bool = typer.Option(False, "--json", help="Emitir salida en JSON"),
) -> None:
    """Run EvaluationGate benchmark (Case 1, full canonical, ambiguous founder suite, or holdout suite)."""
    if holdout:
        resolved_modes = parse_modes_arg(modes, legacy_mode=mode)
        report = run_holdout_benchmark(
            modes=resolved_modes,
            provider_override=provider,
            model_override=model,
            session_id=session_id,
            max_tokens=max_tokens,
        )
        rendered = json.dumps(report, ensure_ascii=False, indent=2)
        if out:
            p = Path(out)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(rendered, encoding="utf-8")
        typer.echo(rendered)
        return
    if ambiguous:
        resolved_modes = parse_modes_arg(modes, legacy_mode=mode)
        report = run_ambiguous_founder_benchmark(
            modes=resolved_modes,
            provider_override=provider,
            model_override=model,
            session_id=session_id,
            max_tokens=max_tokens,
        )
        rendered = json.dumps(report, ensure_ascii=False, indent=2)
        if out:
            p = Path(out)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(rendered, encoding="utf-8")
        typer.echo(rendered)
        return
    if full:
        report = run_evaluation_gate_full(
            provider_override=provider,
            model_override=model,
            include_text_to_sql_all_controls=ab_all,
            run_q16=not skip_q16,
            session_id=session_id,
            max_tokens=max_tokens,
        )
        rendered = json.dumps(report, ensure_ascii=False, indent=2)
        if out:
            p = Path(out)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(rendered, encoding="utf-8")
        typer.echo(rendered)
        return
    case1_modes = parse_modes_arg(modes, legacy_mode=mode) if modes else (("text_to_sql", "ontologia") if mode == "both" else (mode,))
    scores = run_evaluation_gate_case1(
        modes=case1_modes,
        provider_override=provider,
        model_override=model,
        session_id=session_id,
        max_tokens=max_tokens,
    )
    if json_out:
        rendered = eval_scores_to_json(scores)
        if out:
            p = Path(out)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(rendered, encoding="utf-8")
        typer.echo(rendered)
    else:
        render_eval_table(scores, Console())


@app.command("doctor")
def cmd_doctor(
    provider: str | None = typer.Option(None, help="Proveedor LLM a verificar (override sobre .env)"),
    model: str | None = typer.Option(None, help="Modelo override"),
    no_langfuse_check: bool = typer.Option(False, "--no-langfuse-check", help="Omitir chequeo de salud/auth de Langfuse"),
) -> None:
    """Verify Python, dataset, PostgreSQL + Apache AGE, Azurite, LLM credentials, and Langfuse v4 connectivity."""
    report = run_doctor(
        provider_override=provider,
        model_override=model,
        check_langfuse=not no_langfuse_check,
    )
    typer.echo(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["ok"]:
        raise typer.Exit(code=1)


@app.command("run-experiment")
def cmd_run_experiment(
    suite: str = typer.Option(
        "ambiguous",
        "--suite",
        help="Bateria a ejecutar: ambiguous | holdout | canonical | all",
    ),
    modes: str | None = typer.Option(
        None,
        "--modes",
        help="Modos separados por coma (default: ontologia,text_to_sql_gold,text_to_sql_silver)",
    ),
    mode: str = typer.Option("both", "--mode", help="Alias legacy: both (3 vias) | ontologia | text_to_sql_gold | text_to_sql_silver | text_to_sql"),
    provider: str | None = typer.Option(None, "--provider", help="Proveedor LLM: anthropic | gemini | azure_foundry | vertex | vercel | mock"),
    model: str | None = typer.Option(None, "--model", help="Override de modelo"),
    allow_mock: bool = typer.Option(False, "--allow-mock", help="Permitir ejecucion offline con LLM_PROVIDER=mock ($0 USD)"),
    no_langfuse_check: bool = typer.Option(False, "--no-langfuse-check", help="No bloquear si Langfuse no responde"),
    session_id: str | None = typer.Option(None, "--session-id", help="Session ID para agrupar trazas en Langfuse"),
    max_tokens: int | None = typer.Option(None, "--max-tokens", help="Limite maximo de tokens por caso (default 300000; 0 = sin limite)"),
    out_dir: str | None = typer.Option(None, "--out-dir", help="Carpeta donde guardar el reporte JSON y el resumen Markdown"),
    prefix: str | None = typer.Option(None, "--prefix", help="Prefijo de nombre para los archivos generados"),
    no_judge: bool = typer.Option(False, "--no-judge", help="Desactivar LLM-as-a-Judge y usar solo checks deterministas"),
    judge_model: str = typer.Option("claude-sonnet-5-5", "--judge-model", help="Modelo LLM-as-a-Judge en modo ligero (default: claude-sonnet-5-5)"),
) -> None:
    """Unified, guardrailed 3-way experiment runner (preflight + 3-way benchmark + Prompt Caching metrics + JSON/MD summary)."""
    suite_norm = suite.strip().lower()
    if suite_norm not in ("ambiguous", "holdout", "canonical", "all"):
        typer.echo(json.dumps({"error": f"Suite invalida '{suite}'. Usa: ambiguous | holdout | canonical | all"}, ensure_ascii=False))
        raise typer.Exit(code=2)
    try:
        payload = run_unified_experiment(
            suite=suite_norm,  # type: ignore[arg-type]
            mode=mode,
            modes=modes,
            provider_override=provider,
            model_override=model,
            allow_mock=allow_mock,
            check_langfuse=not no_langfuse_check,
            session_id=session_id,
            max_tokens=max_tokens,
            out_dir=out_dir,
            prefix=prefix,
            enable_judge=False if no_judge else None,
            judge_model=judge_model,
        )
    except RuntimeError as exc:
        typer.echo(json.dumps({"error": str(exc)}, ensure_ascii=False, indent=2), err=True)
        raise typer.Exit(code=2)

    compact_summary: dict[str, object] = {
        "session_id": payload["session_id"],
        "suite": payload["suite"],
        "modes": payload["modes"],
        "provider": payload["provider"],
        "model": payload["model"],
        "prompt_cache_ttl": payload["prompt_cache_ttl"],
        "langfuse_host": payload["langfuse_host"],
        "total_tokens": payload["total_tokens"],
        "total_cache_read_tokens": payload["total_cache_read_tokens"],
        "total_cache_write_tokens": payload["total_cache_write_tokens"],
        "total_estimated_cost_usd": payload["total_estimated_cost_usd"],
        "total_cost_without_cache_usd": payload["total_cost_without_cache_usd"],
        "total_cache_savings_usd": payload["total_cache_savings_usd"],
        "artifacts": payload["artifacts"],
    }
    if isinstance(payload.get("ambiguous"), dict):
        a = payload["ambiguous"]
        compact_summary["ambiguous_by_mode"] = {
            m: f"{st['passed']}/{st['total']} (leak_free={st['cut_leak_free_count']}/{st['total']}, cites={st['citations_verified_total']}, ${st['cost_usd']:.6f})"
            for m, st in (a.get("by_mode") or {}).items()
        }
    if isinstance(payload.get("holdout"), dict):
        h = payload["holdout"]
        compact_summary["holdout_by_mode"] = {
            m: f"{st['passed']}/{st['total']} (leak_free={st['cut_leak_free_count']}/{st['total']}, cites={st['citations_verified_total']}, ${st['cost_usd']:.6f})"
            for m, st in (h.get("by_mode") or {}).items()
        }
    if isinstance(payload.get("canonical"), dict):
        c = payload["canonical"]
        compact_summary["canonical_summary"] = {
            "control_ontologia_pass": f"{c['control_cases_passed']}/{c['control_cases_total']}",
            "control_text_to_sql_pass": f"{c['baseline_control_cases_passed']}/{c['baseline_control_cases_total']}",
            "questions_16_ok": f"{c['questions_16_ok']}/{c['questions_16_total']}",
            "total_cache_hit_ratio": c["total_cache_hit_ratio"],
        }
    typer.echo(json.dumps(compact_summary, ensure_ascii=False, indent=2))


@app.command("repl")
def cmd_repl() -> None:
    """Launch interactive Rich terminal REPL."""
    start_repl()


@app.command("serve-worker")
def cmd_serve_worker(poll_interval: float = typer.Option(0.25, help="Intervalo de polling en segundos")) -> None:
    """Run persistent PostgreSQL queue worker daemon."""
    run_worker_loop(poll_interval_seconds=poll_interval)


if __name__ == "__main__":
    app()
