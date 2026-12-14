# Estado de Implementación · PoC Ecommerce Ontology (Taller Brumaveta)

> **Última actualización:** 2026-12-14  
> **Punto de entrada para ejecutar el PoC o correr experimentos:** [app/README.md](../app/README.md) (`scripts/bootstrap.ps1` + `cli doctor` + `cli run-experiment`)  
> **Especificación de referencia:** [SPEC.md](./SPEC.md)  
> **Estado general:** `v3 COMPLETADO Y VALIDADO (48/48 tests pasando · 1 Grafo Apache AGE por Tenant tenant_taller_brumaveta + SCD Tipo 2 · evidence_index deduplicado · 6 Primitivas Genéricas cero acordeón v4.1.0 · Prompt 100% simétrico sin horas hardcodeadas · Evaluador híbrido Guardrails + Juez Sonnet 5.5 ligero · Stack Podman + Langfuse v4 activo en http://127.0.0.1:8000 y http://127.0.0.1:3000)`

## Resumen de bloques de construcción (histórico completado)

> Las bitácoras en [bitacora/](./bitacora/README.md) documentan cómo se construyó el proyecto paso a paso; **no hace falta leerlas** si solo quieres arrancar el PoC o probar modelos con `run-experiment`.

| Bloque | Descripción | Estado | Gate de verificación | Bitácora de cierre |
| :--- | :--- | :--- | :--- | :--- |
| **Bloque 0** | Prerrequisitos locales (Python, `uv`, dataset, Podman + Compose) | `COMPLETADO` | `verify_dataset.py` + `podman ps` + `podman run` + `podman-compose --version` | [bloque-00-completado.md](./bitacora/bloque-00-completado.md) |
| **Bloque 1** | Infra Podman (`Azurite` + `Postgres`) + Pipeline y Ontología Caso 1 (`V-001`) | `COMPLETADO` | `pytest tests/test_bloque_01_pipeline.py` (6/6 passed) | [bloque-01-completado.md](./bitacora/bloque-01-completado.md) |
| **Bloque 2** | Harness `Pydantic AI` (Foundry/Vertex/Vercel/Anthropic/Gemini) + `EvaluationGate` + REPL | `COMPLETADO` | `pytest tests/test_bloque_02_harness.py` (6/6 passed) + CLI A/B | [bloque-02-completado.md](./bitacora/bloque-02-completado.md) |
| **Bloque 3A** | Ampliación Casos 2–5 (Shopify bitemporal, Buen Fin MX, Caja, `PO-00663`) | `COMPLETADO` | `pytest tests/test_bloque_03a_casos.py` (5/5 passed) | [bloque-03a-completado.md](./bitacora/bloque-03a-completado.md) |
| **Bloque 3B** | Ampliación Casos 6–9 (Meta/Soporte, `V-076`, Auditoría 3PL, CRO móvil, vistas ejecutivas) | `COMPLETADO` | `pytest tests/test_bloque_03b_casos.py` (7/7 passed) | [bloque-03b-completado.md](./bitacora/bloque-03b-completado.md) |
| **Bloque 4** | API `FastAPI` + Worker en cola Postgres + Contenedores Podman + Demo Web/SSE + `/graph` | `COMPLETADO` | `pytest tests/test_bloque_04_e2e.py` (5/5 passed) | [bloque-04-completado.md](./bitacora/bloque-04-completado.md) |
| **Operación** | `scripts/bootstrap.ps1` + `cli doctor` + `cli run-experiment` (guardrails anti-mock + caché + pricing Claude 5.5) | `COMPLETADO` | `pytest tests/test_experiment_runner.py` (4/4 passed) | [app/README.md](../app/README.md) |
| **Bloque 5 (v2)** | Migración PostgreSQL 16 + Apache AGE 1.5.0 + Validación bloqueante transaccional + 6 Primitivas Genéricas (cero acordeón, catálogo `v4.1.0` sin spoilers, simulador genérico, cero `rdflib`/`pyshacl` runtime) + Benchmark justo 3 vías hermético (`operations_documents` excluida de baselines SQL + evaluador `HOLD-06` sin falsos negativos sobre contexto real Meta/Google) + Suite Holdout | `COMPLETADO` | `pytest tests/test_bloque_05_age_primitives.py` (10/10 passed) | [bloque-05-v2-age-primitivas-completado.md](./bitacora/bloque-05-v2-age-primitivas-completado.md) |
| **Bloque 6 (v3)** | **Arquitectura Empresarial:** 1 único grafo Apache AGE por tenant (`tenant_taller_brumaveta`) + **SCD Tipo 2** en nodos y aristas (cero `DROP+CREATE`, cero duplicación), `ontology.evidence_index` deduplicado por documento, validación bloqueante SCD2 (`ROLLBACK` por lote), modo operativo por defecto «Vigente (hoy)» + auditoría `as_of` en API/CLI/UI, vista Delta SCD2 (abiertas vs. cerradas) en `/graph`, y `observed_unit_price_usd_cents` en Gold | `COMPLETADO` | `pytest tests/test_bloque_06_single_graph_scd2.py` (5/5 passed) · **Regresión total: 48/48 passed** | [bloque-06-v3-single-graph-scd2-completado.md](./bitacora/bloque-06-v3-single-graph-scd2-completado.md) |

---

## Experimentos con LLM real + Langfuse v4 self-hosted (Benchmark Justo · Cero Acordeón)

1. **Benchmark justo v3 simétrico + Juez Sonnet 5.5 ligero (`Haiku 5.5` vs. `Sonnet 5.5` vs. `Opus 5.5` · 2026-12-14 · vigente):**
   - **Sesiones Langfuse v4 limpias (prompt 100% simétrico sin horas hardcodeadas + sandbox SQL sin `operations_documents` + evaluador híbrido Guardrails + Juez `claude-sonnet-5-5` `between_tools`/`effort=low`):**
     - `exp-brumaveta-haiku-5-5-v3-sym-judge-holdout` (`21` corridas) · `exp-brumaveta-haiku-5-5-v3-hermetic-ambiguous` (`27` corridas)
     - `exp-brumaveta-sonnet-5-5-v3-sym-judge-holdout` (`14` corridas)
     - `exp-brumaveta-opus-5-5-v3-sym-judge-holdout` (`14` corridas)
   - **Resultados Holdout 1:1 (Evaluación híbrida · 7 preguntas · cero spoilers):**
     - **Con Ontología v3 (`ontologia`):** **Opus 5.5 `7/7 (100.0%, $0.7407)`** = **Sonnet 5.5 `7/7 (100.0%, $0.3767 · 2× más barato)`** > **Haiku 5.5 `6/7 (85.7%, $0.0180 · 41× más barato que Opus)`** (`7/7` en código; juez detectó matiz en `HOLD-02`), todos con **0 fugas temporales (`7/7`)**.
     - **Sin Ontología · Gold SQL (`text_to_sql_gold`):** **Opus 5.5 `4/7 (57.1%, $0.9816)`** = **Haiku 5.5 `4/7 (57.1%, $0.0706)`** (techo tabular puro sin docs) · **Sonnet 5.5 `3/7 (42.9%, $0.4471)`** (`4/7` en código; juez detectó mención sutil de revisión futura en `HOLD-03`).
     - **Sin Ontología · Silver SQL (`text_to_sql_silver`):** **Haiku 5.5 `3/7 (42.9%, $0.0361)`**.
   - **Haiku 5.5 en Ambiguous (9 preguntas estilo fundador):** `ontologia` **7/9 (`9/9` sin fuga, `\$0.0403`)** vs. `text_to_sql_gold` **4/9 (`8/9` sin fuga, `\$0.0318`)** vs. `text_to_sql_silver` **0/9 (`\$0.0438`)**.
   - **Evidencia:** [Dashboard gráfico comparativo](./dashboard-comparativo-modelos-ontologia.html) · [Haiku Holdout](./ejemplos-experimentos/claude-haiku-5-5-v3-single-graph-scd2/exp-haiku-5-5-v3-scd2-holdout-resumen.md) · [Sonnet Holdout](./ejemplos-experimentos/claude-sonnet-5-5-v3-single-graph-scd2/exp-sonnet-5-5-v3-scd2-holdout-resumen.md) · [Opus Holdout](./ejemplos-experimentos/claude-opus-5-5-v3-single-graph-scd2/exp-opus-5-5-v3-scd2-holdout-resumen.md) · *(corridas previas pre-fix archivadas en `ejemplos-experimentos/historico-pre-fix-2026-12-13/`)*.

2. **Referencia histórica v2 (2 grafos por corte · `claude-haiku-5-5` · 2026-12-13):**
   - `ontologia`: `12/16` (`75.0%` · Holdout `7/7`, Ambiguous `5/9`, `\$0.0596`) · `text_to_sql_gold`: `7/16` (`43.8%`, `\$0.0620`) · `text_to_sql_silver`: `2/16` (`12.5%`, `\$0.0710`). Ver [claude-haiku-5-5-v2-age-fair/README.md](./ejemplos-experimentos/claude-haiku-5-5-v2-age-fair/README.md).

---

## Nota para correr el experimento con cualquier proveedor LLM

Toda la implementación v3 (1 grafo Apache AGE por tenant `tenant_taller_brumaveta` con SCD Tipo 2, `ontology.evidence_index` deduplicado, validación bloqueante transaccional en Postgres, 6 primitivas genéricas sin spoilers, modo vigente por defecto + auditoría `as_of`, baseline justo `text_to_sql_gold`, `HOLDOUT_UNSEEN_SUITE`, `ModelFactory` multi-proveedor y flujo E2E en contenedores Podman + Langfuse v4) pasa **48/48** en modo determinista `LLM_PROVIDER=mock`.

Para evaluar con cualquier proveedor real sin modificar código, copia [app/.env.example](../app/.env.example) a `app/.env`, completa las credenciales correspondientes y ejecuta:
```powershell
Set-Location app
uv run python -m ecommerce_ontology_worker.cli doctor --provider <proveedor>
uv run python -m ecommerce_ontology_worker.cli run-experiment --suite holdout --modes ontologia,text_to_sql_gold,text_to_sql_silver --provider <proveedor> --model <modelo>
```

---

## Reglas de actualización de este archivo

- Cada vez que se agreguen tests o nuevos bloques/experimentos de referencia, mantener alineado el conteo exacto de `pytest` entre este archivo y [app/README.md](../app/README.md).
- Si una prueba o bloque queda pendiente por un motivo externo (ej. falta de API key), registrarlo explícitamente aquí.
