# Cierre del Bloque 2 · Harness desacoplado (`Pydantic AI`) + `EvaluationGate` + REPL (Caso 1)

- **Fecha:** 2026-12-07
- **Responsable / Agente:** Antigravity (ejecución autónoma `/goal` con skill `poc-brumaveta`)
- **Estado:** COMPLETADO (en modo determinista `mock`; listo para proveedor LLM real al configurar `.env`)
- **Validación del bloque anterior:** `uv run pytest tests/test_bloque_01_pipeline.py -v` → `6 passed` (y regresión acumulada Bloques 1+2 → `11 passed in 51.20s`).

## 1. Resumen de lo implementado
- **Compuerta de acceso y presupuesto (`services/worker/ecommerce_ontology_worker/policy.py`):**
  - Valida `store_id`, `role` (`Finanzas`, `Compras`, `Marketing`, `Soporte`), `cut_t`, `mode` (`ontologia` | `text_to_sql`) y presupuesto de pasos antes de tocar datos o modelos.
  - Bloquea en frontera cualquier intento de lectura a `expected.json`, `bronze/`, `raw/` o temas fuera del permiso del rol, persistiendo cada ejecución en `harness.audit_runs` y cada denegación en `harness.access_denials` en PostgreSQL.
- **`ModelFactory` multi-proveedor (`services/worker/ecommerce_ontology_worker/model_factory.py`):**
  - Conmuta vía `.env` (`LLM_PROVIDER`, `LLM_MODEL`) entre **Azure AI Foundry** (`AzureProvider` + `OpenAIChatModel`), **Google Vertex AI** (`GoogleModel` + `google-cloud`), **Vercel AI Gateway** (`VercelProvider` + `OpenAIChatModel`) y **`mock`** (`FunctionModel` de Pydantic AI que ejecuta el ciclo real de llamadas a herramientas y salida estructurada `RunResult`).
- **Glosario *EvoOntology* v1 (`services/worker/glossary/evontology_v1.json` + `glossary.py`):**
  - Términos versionados: `stock_vendible`, `ritmo_7d`, `cobertura_dias`, `revision_eta_vigente` y `promocion_expuesta`, filtrados por rol.
- **Herramientas tipadas Pydantic (`services/worker/ecommerce_ontology_worker/tools.py`):**
  - `query_gold_metric` (DuckDB sobre Parquet Gold en Azurite/cache), `query_rdf_graph` (SPARQL sobre grafo nombrado del corte `T` en `TriG`), `lookup_evidence` (lector puntual `PROV-O` con revalidación de corte y rol sobre `evidencia` saneada), `simulate_scenario` (proyecciones explícitas) y `sql_readonly_query` (solo en modo baseline `text_to_sql` sobre Silver).
- **Agente, `EvaluationGate`, REPL y CLI (`agent.py`, `eval_gate.py`, `repl.py`, `cli.py`, `Dockerfile`):**
  - `Data Analyst Agent` en `Pydantic AI` con `AnalystDeps` y salida tipada `RunResult`.
  - Runner CLI A/B (`text_to_sql` vs. `ontologia`) contra `expected.json` (aislado exclusivamente en el evaluador) con tabla `rich` y reporte JSON.
  - REPL interactivo con `rich` para cambiar `rol`, `corte`, `modo` y `proveedor` en vivo.

## 2. Archivos creados o modificados
- `app/services/worker/glossary/evontology_v1.json`
- `app/services/worker/ecommerce_ontology_worker/{glossary.py,policy.py,model_factory.py,tools.py,agent.py,eval_gate.py,repl.py,cli.py}`
- `app/services/worker/Dockerfile`
- `app/tests/test_bloque_02_harness.py`

## 3. Evidencia de pruebas y compuerta de aceptación (Gate 2 + Regresión 1+2)

```text
$ cd app && uv run python -m ecommerce_ontology_worker.cli eval --mode both --json
[
  {"case_id": "case_01_shared_inventory", "cut_t": "2026-11-23T14:00:00Z", "mode": "text_to_sql", "exact_match": false, "cut_leak_free": false, "citations_verified": 0, "notes": "avail=137 (exp 139), cov=None (exp 20.70), eta=None (exp 2026-11-27T10:00:00Z)"},
  {"case_id": "case_01_shared_inventory", "cut_t": "2026-11-23T18:30:00Z", "mode": "text_to_sql", "exact_match": false, "cut_leak_free": false, "citations_verified": 0, "notes": "avail=137 (exp 137), cov=None (exp 20.40), eta=None (exp 2026-12-03T10:00:00Z)"},
  {"case_id": "case_01_shared_inventory", "cut_t": "2026-11-23T14:00:00Z", "mode": "ontologia",   "exact_match": true,  "cut_leak_free": true,  "citations_verified": 1, "notes": "avail=139 (exp 139), cov=20.7 (exp 20.70), eta=2026-11-27T10:00:00Z (exp 2026-11-27T10:00:00Z)"},
  {"case_id": "case_01_shared_inventory", "cut_t": "2026-11-23T18:30:00Z", "mode": "ontologia",   "exact_match": true,  "cut_leak_free": true,  "citations_verified": 3, "notes": "avail=137 (exp 137), cov=20.4 (exp 20.40), eta=2026-12-03T10:00:00Z (exp 2026-12-03T10:00:00Z)"}
]

$ cd app && uv run pytest -v
tests/test_bloque_01_pipeline.py::test_01_bronze_azurite_and_postgres_no_expected_json PASSED [  9%]
tests/test_bloque_01_pipeline.py::test_02_cut_1400_v001_metrics_and_no_future_leak PASSED [ 18%]
tests/test_bloque_01_pipeline.py::test_03_cut_1830_v001_metrics_and_provo_citations PASSED [ 27%]
tests/test_bloque_01_pipeline.py::test_04_immutability_and_idempotency PASSED [ 36%]
tests/test_bloque_01_pipeline.py::test_05_negative_shacl_blocks_invalid_revisions PASSED [ 45%]
tests/test_bloque_01_pipeline.py::test_06_sql_sparql_consistency_and_zero_rate_guard PASSED [ 54%]
tests/test_bloque_02_harness.py::test_01_ontologia_case1_both_cuts_exact_and_no_leak PASSED [ 63%]
tests/test_bloque_02_harness.py::test_02_evaluation_gate_dual_ab_text_to_sql_vs_ontologia PASSED [ 72%]
tests/test_bloque_02_harness.py::test_03_access_control_denials_and_postgres_audit PASSED [ 81%]
tests/test_bloque_02_harness.py::test_04_model_factory_switches_providers_by_env PASSED [ 90%]
tests/test_bloque_02_harness.py::test_05_v001_scenario_simulation_marked_as_projection PASSED [100%]
====================== 11 passed, 25 warnings in 51.20s =======================
```

## 4. Checklist de criterios de aceptación de SPEC.md
- [x] Modo `ontologia` reproduce cifras y citas exactas del Caso 1 en ambos cortes (`14:00` y `18:30 UTC`) y no filtra el aviso de las `16:00` al corte `14:00`.
- [x] `EvaluationGate` corre en modo dual (`text_to_sql` vs. `ontologia`) emitiendo exactitud, fugas de corte, citas verificables, latencia y tokens.
- [x] Roles no autorizados, intentos de leer `bronze` / `expected.json` y consultas fuera de corte son rechazados y auditados en PostgreSQL (`harness.access_denials` y `harness.audit_runs`).
- [x] `ModelFactory` cambia de proveedor (`azure_foundry` / `vertex` / `vercel` / `mock`) exclusivamente por variables de entorno.

## 5. Desviaciones, notas técnicas o pendientes para el siguiente bloque
- **Credenciales LLM reales (opcionales para pruebas con modelo remoto):** No hay credenciales configuradas en `app/.env`; el arnés y todas las compuertas se validaron con `LLM_PROVIDER=mock` (`FunctionModel` de Pydantic AI). Para correr `EvaluationGate` contra un modelo real, crear `app/.env` a partir de `.env.example` y definir `LLM_PROVIDER=azure_foundry` (`AZURE_FOUNDRY_ENDPOINT`, `AZURE_FOUNDRY_API_KEY`, `AZURE_FOUNDRY_DEPLOYMENT`), o bien `vertex` (`VERTEX_PROJECT_ID`) o `vercel` (`VERCEL_AI_GATEWAY_API_KEY`).
- **Siguiente paso:** Iniciar Bloque 3A (Casos 2–5: Shopify bitemporal, Buen Fin MX 2025 vs 2026, Caja QuickBooks y `PO-00663`).
