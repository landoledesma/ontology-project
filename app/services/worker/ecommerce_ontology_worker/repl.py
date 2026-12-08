from __future__ import annotations

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt
from rich.table import Table

from ecommerce_ontology_core.models import CUT_AFTER, CUT_BEFORE, VALID_ROLES
from ecommerce_ontology_worker.agent import run_analyst


def start_repl() -> None:
    console = Console()
    role = "Compras"
    cut_t = CUT_BEFORE
    mode = "ontologia"
    provider = "mock"

    console.print(
        Panel.fit(
            "[bold cyan]Ecommerce Ontology · Company Brain · REPL Interactivo (Taller Brumaveta)[/bold cyan]\n"
            "Comandos: /role <Finanzas|Compras|Marketing|Soporte>, /cut <14:00|18:30>, "
            "/mode <ontologia|text_to_sql>, /provider <mock|azure_foundry|vertex|vercel>, /exit",
            border_style="cyan",
        )
    )

    while True:
        prompt_label = f"[bold green]{role}[/bold green] | [yellow]{cut_t}[/yellow] | [magenta]{mode}[/magenta] ({provider}) > "
        try:
            line = Prompt.ask(prompt_label).strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not line:
            continue
        if line in ("/exit", "/quit"):
            break
        if line.startswith("/role "):
            cand = line.split(" ", 1)[1].strip()
            if cand in VALID_ROLES:
                role = cand
            else:
                console.print(f"[red]Rol invalido. Opciones: {', '.join(VALID_ROLES)}[/red]")
            continue
        if line.startswith("/cut "):
            cand = line.split(" ", 1)[1].strip()
            cut_t = CUT_BEFORE if "14" in cand else CUT_AFTER
            continue
        if line.startswith("/mode "):
            cand = line.split(" ", 1)[1].strip()
            if cand in ("ontologia", "text_to_sql"):
                mode = cand
            continue
        if line.startswith("/provider "):
            provider = line.split(" ", 1)[1].strip()
            continue

        result, meta = run_analyst(
            question=line,
            role=role,
            cut_t=cut_t,
            mode=mode,
            provider_override=provider,
        )
        style = "green" if result.status == "ok" else "red"
        console.print(
            Panel(
                f"{result.summary}\n\n"
                f"[dim]Estado: {result.status} | Corte: {result.cut_t} | Herramientas: {', '.join(result.tool_calls)} | "
                f"Latencia: {meta['latency_ms']} ms | RunID: {meta['run_id']}[/dim]",
                title=f"Respuesta ({result.mode} · {result.provider}/{result.model})",
                border_style=style,
            )
        )
        if result.citations:
            tbl = Table(title="Citas PROV-O Verificadas")
            tbl.add_column("ID")
            tbl.add_column("Fuente")
            tbl.add_column("Localizador")
            tbl.add_column("Known At")
            for c in result.citations:
                tbl.add_row(c.evidence_id, c.source_path, c.locator, c.known_at)
            console.print(tbl)
