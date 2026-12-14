# Bitácora · Bloque 5 (v2): Evolución Arquitectónica (PostgreSQL + Apache AGE + Primitivas Genéricas + Benchmark Justo 3 Vías)

- **Fecha:** 2026-12-11
- **Estado:** `COMPLETADO`
- **Compuerta de regresión:** `38 passed, 0 failed` (`uv run pytest -v`) + `cli doctor` OK + Stack Podman + Langfuse v4 healthy

## 1. Cambios implementados por bloque

### Bloque A · Infraestructura y Motor de Grafo en PostgreSQL + Apache AGE
- [compose.yaml](../../app/compose.yaml): migración de `postgres:16-alpine` a `docker.io/apache/age:release_PG16_1.5.0` (con recreación limpia del volumen `app_pgdata` para evitar incompatibilidad de collation musl→glibc).
- [db.py](../../app/packages/core/ecommerce_ontology_core/db.py): `CREATE EXTENSION IF NOT EXISTS age;` y `pg_trgm`, nueva tabla `ontology.graph_validations`, columnas `graph_name`/`node_count`/`edge_count`/`validation_conforms` en `ontology.graph_versions`, e índices GIN FTS + trigram sobre `ontology.evidence_index`.
- [graph_store.py](../../app/packages/core/ecommerce_ontology_core/graph_store.py): nuevo puerto `GraphStorePort` + implementación `PostgresAgeGraphStore` (gestión de grafos nombrados por corte `brumaveta_corte_*`, helpers seguros `LOAD 'age'; SET search_path`, parseo `agtype`, escritura transaccional, búsqueda RBAC y traversal acotado `1 <= max_hops <= 3` con amortiguación de supernodos).
- [pyproject.toml](../../app/pyproject.toml): retiro de `rdflib` y `pyshacl` de las dependencias runtime (conservando `ontologia.ttl` y `restricciones.ttl` solo como documentación de referencia W3C en `services/pipeline/ontology/`).
- [bootstrap.ps1](../../app/scripts/bootstrap.ps1): agregado `CREATE EXTENSION IF NOT EXISTS age;` en la BD `langfuse` para compatibilidad total con las migraciones Prisma de Langfuse v4 bajo el hook `shared_preload_libraries=age`.

### Bloque B · Pipeline AGE, Validación Bloqueante Transaccional y Explorador Visual
- [ontology.py](../../app/services/pipeline/ecommerce_ontology_pipeline/ontology.py), [ontology_cases_3a.py](../../app/services/pipeline/ecommerce_ontology_pipeline/ontology_cases_3a.py), [ontology_cases_3b.py](../../app/services/pipeline/ecommerce_ontology_pipeline/ontology_cases_3b.py): reemplazado el llenado de `rdflib.Graph` + `.trig` por el builder neutro `CutGraphBuilder` que persiste cada corte en Apache AGE dentro de una sola transacción PostgreSQL (`BEGIN → evidence_index → AGE → validación → ROLLBACK/COMMIT`).
- [graph_validator.py](../../app/services/pipeline/ecommerce_ontology_pipeline/graph_validator.py): validación bloqueante declarativa en SQL/openCypher (`GraphValidationError` + `ROLLBACK` automático si falla): cardinalidad única `OrdenCompra → RevisionETA`, evidencia obligatoria `WAS_DERIVED_FROM`, bloqueo de fugas futuras (`known_at <= cut_t`, `extracted_at <= cut_t`), integridad referencial contra `ontology.evidence_index` e invariantes de dominio (paridad completa con Casos 1–9).
- [graph_view.py](../../app/services/api/ecommerce_ontology_api/graph_view.py): `/api/ontology/graph` lee directamente desde `PostgresAgeGraphStore` (instancias `focus`/`full`/`delta`) y `semantic_catalog.json` (esquema conceptual), sin tocar ningún `.trig`.

### Bloque C · Agente Honesto (6 Primitivas Genéricas sin Acordeón + 3 Modos)
- [models.py](../../app/packages/core/ecommerce_ontology_core/models.py) & [policy.py](../../app/services/worker/ecommerce_ontology_worker/policy.py): `AgentMode = Literal["ontologia", "text_to_sql_gold", "text_to_sql_silver", "text_to_sql"]` (alias de compatibilidad hacia `text_to_sql_silver`) y guardrails RBAC indirectos para Marketing/Soporte.
- [semantic_catalog.json](../../app/services/worker/glossary/semantic_catalog.json) & [glossary.py](../../app/services/worker/ecommerce_ontology_worker/glossary.py): catálogo único de glosario, metadatos completos de las 20 tablas Gold + `operations_targets` y esquema del grafo AGE; incluye `gold_metadata_prompt_block` estilo Unity Catalog para `text_to_sql_gold`.
- [tools.py](../../app/services/worker/ecommerce_ontology_worker/tools.py) & [agent.py](../../app/services/worker/ecommerce_ontology_worker/agent.py): retirados `handlers_3a.py`, `handlers_3b.py`, los 17 `GoldMetricName` y los 6 `RdfQueryName`. Implementadas las 6 primitivas genéricas (`inspect_semantic_catalog`, `query_gold_sql` con vistas DuckDB recortadas obligatoriamente a `WHERE cut_t = ctx.cut_t`, `search_graph`, `traverse_graph`, `search_evidence`/`lookup_evidence`, `simulate_scenario`) y el baseline justo `execute_sql_readonly_gold_baseline`.
- [model_factory.py](../../app/services/worker/ecommerce_ontology_worker/model_factory.py) & [index.html](../../app/services/api/web/index.html): mock determinista actualizado para ejercitar las primitivas reales y selector de 3 modos en la UI web.

### Bloque D · Benchmark Justo de 3 Vías y Suite Holdout
- [ambiguous_eval.py](../../app/services/worker/ecommerce_ontology_worker/ambiguous_eval.py): soporte nativo de 3 modos (`ontologia`, `text_to_sql_gold`, `text_to_sql_silver`) y nueva batería `HOLDOUT_UNSEEN_SUITE` (7 preguntas nuevas: ad-hoc SKUs excluyendo V-001, multi-dominio pauta+inventario+política, bitemporalidad documental 14:00 vs 18:30, linaje multi-salto PO-00663, trampa no observable TikTok/EUR y RBAC indirecto Marketing).
- [experiment_runner.py](../../app/services/worker/ecommerce_ontology_worker/experiment_runner.py) & [cli.py](../../app/services/worker/ecommerce_ontology_worker/cli.py): `--suite holdout`, `--modes`, chequeo de Apache AGE y `graph_validations` en `doctor`, y reporte Markdown comparativo de 3 vías lado a lado.

## 2. Evidencia de verificación
- `.\scripts\bootstrap.ps1 -WithLangfuse -ResetLangfuse -SkipBuild`:
  - API healthy (`http://127.0.0.1:8000/health`), Langfuse v4 healthy (`http://127.0.0.1:3000/api/public/health`).
  - `run-all`: `brumaveta_corte_20261123t1400z` (`283` nodos / `313` aristas), `brumaveta_corte_20261123t1830z` (`298` nodos / `332` aristas), `122` registros en `ontology.evidence_index`, 20 tablas Gold publicadas.
  - `uv run pytest -v`: **38 passed, 0 failed** (incluyendo `tests/test_bloque_05_age_primitives.py` 6/6 y `tests/test_bloque_04_e2e.py` 5/5).
  - `cli doctor`: `ok: true`, `age_version: "1.5.0"`, `graphs_published: 2`, `graph_validations_passed: 2`, `langfuse.healthy: true`, `langfuse.auth_ok: true`.
