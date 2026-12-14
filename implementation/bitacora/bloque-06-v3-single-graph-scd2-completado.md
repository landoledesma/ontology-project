# Cierre del Bloque 6 (v3) · Arquitectura Empresarial: 1 Grafo por Tenant + SCD Tipo 2

- **Fecha:** 2026-12-13
- **Responsable / Agente:** Antigravity
- **Estado:** COMPLETADO
- **Validación del bloque anterior:** Bloque 5 (v2) `COMPLETADO` (`39/39` tests pasando, PostgreSQL 16 + Apache AGE 1.5.0 + 6 primitivas genéricas sin spoilers).

## 1. Resumen de lo implementado

Se eliminaron las 4 simplificaciones de demo de la v2 para que la topología física y lógica del PoC sea idéntica a producción en Azure (donde escalar a 365 lotes diarios o múltiples empresas solo requiere cómputo, no rediseño):

1. **Pilar 1 · Un solo grafo Apache AGE por tenant + SCD Tipo 2 (`graph_store.py`, `ontology.py`, `ontology_cases_3a.py`, `ontology_cases_3b.py`):**
   - Reemplazados los grafos por corte (`brumaveta_corte_*`) por un **único grafo físico por empresa**: `tenant_taller_brumaveta` (`age_graph_name_for_tenant(store_id)`), limpiando automáticamente los grafos legacy en el pipeline.
   - Implementado `apply_batch_scd2_in_tx(conn, store_id, batch_as_of, nodes, edges, full_snapshot=...)` con metadatos estándar SCD Tipo 2 en cada vértice y arista (`store_id`, `version_id`, `valid_from`, `valid_to`, `known_at`, `is_current`, `content_hash`).
   - En el lote `18:30`, **273 nodos estables** y **299 aristas** se reutilizan sin duplicación; solo **7 nodos mutables** (`ObservacionStock` de `V-001`, `bill-BILL-00712`, etc.) cierran su v1 (`valid_to=18:30, is_current=false`) y abren v2 (`valid_from=18:30, valid_to=NULL, is_current=true`); **3 nodos desplazados** (incluyendo la `RevisionETA` anterior de `PO-DEMO-20261116`) se cierran y **18 eventos tardíos** nuevos se insertan.
   - `search_nodes`, `traverse` y `get_subgraph` soportan `as_of=None` (default operativo `is_current = true`) y viaje en el tiempo `as_of=T` sobre el **mismo grafo único**, usando `version_id` en el BFS para impedir cruces con aristas cerradas.
2. **Pilar 2 · `ontology.evidence_index` único por documento (`db.py`, `ontology.py`, `tools.py`):**
   - Agregadas columnas `store_id`, `valid_from`, `valid_to`, `is_current` e índice `idx_evidence_index_store_known`.
   - Eliminados los sufijos `-corte-1400`/`-corte-1830` en todos los documentos y filas estables (`ev-policy-promotion`, `ev-3pl-rate-card`, `ev-supplier-eta-update-p1`, `ev-email-supplier-v001`, etc.): cada documento existe **exactamente una vez** en PostgreSQL.
   - `search_evidence` y `lookup_evidence` filtran por `store_id` y `known_at <= as_of AND extracted_at <= as_of` (o `is_current = TRUE` en modo vigente).
3. **Pilar 3 · Validación bloqueante transaccional SCD Tipo 2 (`graph_validator.py`):**
   - `validate_age_graph_in_tx` valida la vista activa al `batch_as_of` sobre el único grafo (`tenant_taller_brumaveta`), incorporando unicidad SCD2 (`scd2_single_active_version`), `node_no_future_leak`, cardinalidad exacta de `OrdenCompra -> 1 RevisionETA` vigente ignorando revisiones históricas ya cerradas, e integridad referencial contra `ontology.evidence_index` deduplicado. Ante cualquier infracción ejecuta `ROLLBACK` atómico del lote dejando intacto el estado previo del grafo único.
4. **Pilar 4 · Capa Gold y UX orientadas a producción (`gold_stock_envejecido_cuts.sql`, `semantic_catalog.json`, `policy.py`, `tools.py`, `agent.py`, `cli.py`, `main.py`, `graph_view.py`, `index.html`, `graph.html`):**
   - **Modo por defecto = «Vigente (hoy)»:** `cut_t`/`as_of` ahora es opcional en API (`/api/queries`, `/api/ontology/graph`, `/api/evidence/{id}`, `/api/proposals`), CLI (`ask`) y UI web (`/` y `/graph`), ofreciendo un selector discreto de auditoría temporal `as_of`.
   - **`/graph` con visualización SCD Tipo 2:** lee siempre de `tenant_taller_brumaveta`; en vista `Delta SCD2 (último lote)` distingue visualmente versiones abiertas (`★`, halo dorado) y versiones históricas cerradas (`⊘`, estilo punteado).
   - **Mejora limpia en Gold para `AMB-08`:** agregada columna bitemporal `observed_unit_price_usd_cents` a `gold_stock_envejecido_cuts` y documentado `list_price_usd` opcional en `simulate_scenario` (cero acordeón).
5. **Pilar 5 · Pruebas de escala (`44/44`) y re-evaluación justa con `claude-haiku-5-5`:**
   - Nueva suite `tests/test_bloque_06_single_graph_scd2.py` (5 tests) demostrando 1 único grafo tras 3 lotes, 0 duplicación de entidades estables, 0 fugas al consultar `14:00` sobre el grafo que ya contiene `18:30`, `ROLLBACK` atómico ante lotes corruptos y uso de `observed_unit_price_usd_cents` desde Gold.
   - Reconstruidas imágenes Podman, reiniciado Langfuse v4 limpio y re-ejecutado benchmark justo 3 vías (`48` corridas).

## 2. Archivos creados o modificados

- `app/packages/core/ecommerce_ontology_core/models.py` — `DEFAULT_STORE_ID`, `DEFAULT_LATEST_CUT`, `tenant_graph_uri`.
- `app/packages/core/ecommerce_ontology_core/db.py` — columnas SCD2/`store_id` en `ontology.evidence_index` y `ontology.graph_versions`, helper `get_latest_published_cut`.
- `app/packages/core/ecommerce_ontology_core/graph_store.py` — `age_graph_name_for_tenant`, `is_version_active`, `apply_batch_scd2_in_tx`, `drop_legacy_cut_graphs`, consultas SCD2 por `as_of` o estado vigente (`is_current`).
- `app/services/pipeline/ecommerce_ontology_pipeline/graph_validator.py` — validación bloqueante sobre el slice SCD2 activo del grafo único.
- `app/services/pipeline/ecommerce_ontology_pipeline/ontology.py`, `ontology_cases_3a.py`, `ontology_cases_3b.py` — publicación incremental SCD2 en `tenant_taller_brumaveta` y evidencias únicas sin sufijo `-corte-`.
- `app/services/pipeline/dbt_project/models/gold/cases_3b/gold_stock_envejecido_cuts.sql` — columna `observed_unit_price_usd_cents`.
- `app/services/worker/glossary/semantic_catalog.json` — metadata de `observed_unit_price_usd_cents` (sin spoilers).
- `app/services/worker/ecommerce_ontology_worker/policy.py`, `tools.py`, `agent.py`, `cli.py` — modo vigente por defecto (`use_current_state`), consultas SCD2 y evidencia deduplicada, lectura Gold en simulador.
- `app/services/api/ecommerce_ontology_api/main.py`, `graph_view.py`, `web/index.html`, `web/graph.html`, `web/report.html` — `as_of` opcional, vista Delta SCD2 (abiertas vs. cerradas) y reporte v3.
- `app/tests/test_bloque_06_single_graph_scd2.py` (nuevo) y adaptaciones puntuales en `test_bloque_01_pipeline.py`, `test_bloque_02_harness.py`, `test_bloque_04_e2e.py`, `test_bloque_05_age_primitives.py`.

## 3. Evidencia de pruebas y compuerta de aceptación (Gate 6)

### Pipeline SCD Tipo 2 (`migrate` + `build-gold` + `build-ontology`)
```text
Done. PASS=27 WARN=0 ERROR=0 SKIP=0 NO-OP=0 TOTAL=27
graph_name: "tenant_taller_brumaveta"
2026-11-23T14:00:00Z -> nodes_inserted=283, edges_inserted=313
2026-11-23T18:30:00Z -> nodes_unchanged=273, nodes_versioned=7, nodes_closed=3, nodes_inserted=18,
                        edges_unchanged=299, edges_closed=14, edges_inserted=33,
                        active_node_count=298, active_edge_count=332
```

### Regresión completa (`uv run pytest -v`)
```text
44 passed, 2 warnings in 225.94s (0:03:45)
```

### Benchmark justo 3 vías con `claude-haiku-5-5` en Langfuse v4 limpio (48 corridas · cero acordeón)
- **`ontologia` (1 Grafo SCD2 `tenant_taller_brumaveta` + 6 primitivas + `PROV-O`):** **`15/16` PASS estricto (93.8%)** — **`7/7` (100.0%) Holdout** + **`8/9` (88.9%) Ambiguous** (`AMB-08` aprobado `4/4`), **`16/16` (100.0%) sin fuga temporal**, `957,245` tokens (`72.7%` cache hit), **\$0.064168 USD** (**\$0.004011/consulta**).
- **`text_to_sql_gold` (Gold + Silver sin grafo ni docs):** **`11/16` PASS (68.8%)** (`6/7` Holdout + `5/9` Ambiguous), `15/16` sin fuga, `867,545` tokens, **\$0.068080 USD** (**\$0.004255/consulta**, 6.1% más caro).
- **`text_to_sql_silver` (Silver crudo):** **`3/16` PASS (18.8%)** (`3/7` Holdout + `0/9` Ambiguous), `14/16` sin fuga, `915,318` tokens, **\$0.074829 USD** (**\$0.004677/consulta**, 16.6% más caro).
- **Ahorro total Prompt Caching (`5m`):** **-\$0.138063 USD (-40.0%)**.

## 4. Checklist de criterios de aceptación

- [x] Exactamente 1 grafo Apache AGE por tenant (`tenant_taller_brumaveta`) tras 2 y 3 lotes incrementales (`test_bloque_06_single_graph_scd2.py`).
- [x] Cero duplicación de nodos estables y cierre SCD Tipo 2 exacto (`valid_to`, `is_current=false`) de `ObservacionStock`, `RevisionETA` y `FacturaProveedor`.
- [x] `ontology.evidence_index` deduplicado (1 fila por documento, cero sufijos `-corte-`).
- [x] Cero fugas temporales al consultar `as_of=14:00` sobre el mismo grafo único que ya contiene `18:30` (`16/16` sin fuga en benchmark real + tests).
- [x] `ROLLBACK` atómico ante lotes corruptos sin alterar versiones vigentes del grafo único.
- [x] Modo operativo por defecto «Vigente (hoy)» con auditoría `as_of` opcional en API, CLI y UI (`/` y `/graph`).
- [x] `observed_unit_price_usd_cents` en `gold_stock_envejecido_cuts` resuelve limpiamente `AMB-08` (`4/4` PASS) sin spoilers.
- [x] Regresión completa `44/44` en verde y reporte visual `/report` actualizado.

## 5. Desviaciones, notas técnicas o pendientes

- Ninguna desviación. En `AMB-03 14:00` (`4/5`), `ontologia` respondió con cobertura exacta (`20.7 días`), ETA exacta (`2026-11-27`) y cero fugas temporales, faltando únicamente repetir el entero `139` en el texto narrativo.
