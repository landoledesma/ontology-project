from __future__ import annotations

import json

import typer
from rich.console import Console

from ecommerce_ontology_core.models import CUT_BEFORE
from ecommerce_ontology_worker.agent import run_analyst
from ecommerce_ontology_worker.ambiguous_eval import run_ambiguous_founder_benchmark
from ecommerce_ontology_worker.eval_gate import (
    eval_scores_to_json,
    render_eval_table,
    run_evaluation_gate_case1,
    run_evaluation_gate_full,
)
from ecommerce_ontology_worker.repl import start_repl
from ecommerce_ontology_worker.queue_worker import run_worker_loop

app = typer.Typer(help="Ecommerce Ontology Data Analyst Agent Harness CLI (Pydantic AI)")


@app.command("ask")
def cmd_ask(
    question: str = typer.Argument(..., help="Pregunta de negocio"),
    role: str = typer.Option("Compras", help="Rol: Finanzas | Compras | Marketing | Soporte"),
    cut: str = typer.Option(CUT_BEFORE, help="Corte UTC (2026-11-23T14:00:00Z o 2026-11-23T18:30:00Z)"),
    mode: str = typer.Option("ontologia", help="Modo: ontologia | text_to_sql"),
    provider: str | None = typer.Option(None, help="Proveedor LLM: mock | anthropic | gemini | azure_foundry | vertex | vercel"),
    model: str | None = typer.Option(None, help="Override de modelo"),
    max_tokens: int | None = typer.Option(None, "--max-tokens", help="Limite maximo de tokens por ejecucion (default 300000; 0 = sin limite)"),
) -> None:
    """Run a single question through the Data Analyst Agent harness."""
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
    mode: str = typer.Option("both", help="both | ontologia | text_to_sql"),
    full: bool = typer.Option(False, "--full", help="Correr bateria completa de los 8 casos de control + 16 preguntas"),
    ambiguous: bool = typer.Option(False, "--ambiguous", help="Correr bateria A/B de preguntas ambiguas estilo fundador (sin SKUs ni IDs)"),
    ab_all: bool = typer.Option(False, "--ab-all", help="En --full, correr tambien baseline text_to_sql en los 8 casos de control"),
    skip_q16: bool = typer.Option(False, "--skip-q16", help="En --full, omitir las 16 preguntas abiertas y correr solo los 8 casos de control"),
    session_id: str | None = typer.Option(None, "--session-id", help="Session ID para agrupar trazas en Langfuse"),
    out: str | None = typer.Option(None, "--out", help="Guardar reporte JSON en archivo"),
    provider: str | None = typer.Option(None, help="Proveedor LLM override"),
    model: str | None = typer.Option(None, help="Modelo override"),
    max_tokens: int | None = typer.Option(None, "--max-tokens", help="Limite maximo de tokens por caso (default 300000; 0 = sin limite)"),
    json_out: bool = typer.Option(False, "--json", help="Emitir salida en JSON"),
) -> None:
    """Run EvaluationGate A/B benchmark (Case 1, full 8 cases + 16 questions, or ambiguous founder suite)."""
    if ambiguous:
        modes_amb = ("ontologia", "text_to_sql") if mode == "both" else (mode,)
        report = run_ambiguous_founder_benchmark(
            modes=modes_amb,
            provider_override=provider,
            model_override=model,
            session_id=session_id,
            max_tokens=max_tokens,
        )
        rendered = json.dumps(report, ensure_ascii=False, indent=2)
        if out:
            from pathlib import Path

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
            from pathlib import Path

            p = Path(out)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(rendered, encoding="utf-8")
        typer.echo(rendered)
        return
    modes = ("text_to_sql", "ontologia") if mode == "both" else (mode,)
    scores = run_evaluation_gate_case1(
        modes=modes,
        provider_override=provider,
        model_override=model,
        session_id=session_id,
        max_tokens=max_tokens,
    )
    if json_out:
        rendered = eval_scores_to_json(scores)
        if out:
            from pathlib import Path

            p = Path(out)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(rendered, encoding="utf-8")
        typer.echo(rendered)
    else:
        render_eval_table(scores, Console())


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
