from __future__ import annotations

import json

import typer

from ecommerce_ontology_core.db import run_migrations
from ecommerce_ontology_core.settings import get_settings
from ecommerce_ontology_pipeline.bronze import verify_and_ingest_bronze
from ecommerce_ontology_pipeline.gold import build_gold_dbt
from ecommerce_ontology_pipeline.ontology import build_and_publish_ontology
from ecommerce_ontology_pipeline.silver import build_silver_block1
from ecommerce_ontology_pipeline.silver_cases_3a import build_silver_cases_3a
from ecommerce_ontology_pipeline.silver_cases_3b import build_silver_cases_3b

app = typer.Typer(help="Ecommerce Ontology Brumaveta Data & Ontology Pipeline CLI")


@app.command("migrate")
def cmd_migrate() -> None:
    """Run PostgreSQL schema migrations (catalog, ontology, harness)."""
    run_migrations(get_settings())
    typer.echo("PostgreSQL migrations applied successfully.")


@app.command("ingest-bronze")
def cmd_ingest_bronze(force: bool = False) -> None:
    """Verify brumaveta-raw.zip and upload raw/ + manifest.json to Bronze."""
    res = verify_and_ingest_bronze(force_reupload=force)
    typer.echo(json.dumps(res.__dict__, indent=2))


@app.command("build-silver")
def cmd_build_silver() -> None:
    """Build Silver Parquet tables (Blocks 1 + 3A + 3B) and sanitized evidencia."""
    s1 = build_silver_block1()
    s3a = build_silver_cases_3a()
    s3b = build_silver_cases_3b()
    typer.echo(json.dumps({"block1": s1.__dict__, "block3a": s3a, "block3b": s3b}, indent=2))


@app.command("build-gold")
def cmd_build_gold() -> None:
    """Run dbt-duckdb models and publish Gold Parquet."""
    res = build_gold_dbt()
    typer.echo(json.dumps({"duckdb_path": str(res.duckdb_path), "gold_tables": res.gold_tables}, indent=2))


@app.command("build-ontology")
def cmd_build_ontology() -> None:
    """Build Apache AGE graphs per cut, run blocking Postgres/openCypher validation, and publish."""
    res = build_and_publish_ontology()
    typer.echo(json.dumps(res.__dict__, indent=2))


@app.command("run-all")
def cmd_run_all(force_bronze: bool = False) -> None:
    """Run full pipeline end-to-end: migrate -> bronze -> silver (1+3A+3B) -> gold -> ontology."""
    cfg = get_settings()
    run_migrations(cfg)
    b = verify_and_ingest_bronze(cfg, force_reupload=force_bronze)
    s1 = build_silver_block1(cfg)
    s3a = build_silver_cases_3a(cfg)
    s3b = build_silver_cases_3b(cfg)
    g = build_gold_dbt(cfg)
    o = build_and_publish_ontology(cfg)
    typer.echo(
        json.dumps(
            {
                "bronze": b.__dict__,
                "silver": {"block1": s1.__dict__, "block3a": s3a, "block3b": s3b},
                "gold": {"duckdb_path": str(g.duckdb_path), "gold_tables": g.gold_tables},
                "ontology": o.__dict__,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    app()
