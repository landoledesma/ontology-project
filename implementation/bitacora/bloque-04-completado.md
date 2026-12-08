# Cierre del Bloque 4 · API `FastAPI` + Worker en Cola + Demo Funcional en Contenedores Podman

- **Fecha:** 2026-12-07
- **Responsable / Agente:** Antigravity (ejecución autónoma `/goal` con skill `poc-brumaveta`)
- **Estado:** COMPLETADO
- **Validación del bloque anterior:** Regresión total acumulada Bloques 1 + 2 + 3A + 3B + 4 → `27 passed in 136.67s` (6/6 Bloque 1 + 5/5 Bloque 2 + 5/5 Bloque 3A + 6/6 Bloque 3B + 5/5 Bloque 4).

## 1. Resumen de lo implementado
- **Worker demonio sobre cola PostgreSQL (`services/worker/ecommerce_ontology_worker/queue_worker.py` + `cli.py serve-worker`):**
  - Reclama trabajos `queued` atómicamente con `FOR UPDATE SKIP LOCKED` en `harness.jobs`, ejecuta `run_analyst` (`Pydantic AI`) emitiendo eventos de progreso en tiempo real hacia `events_json`, persiste resultado estructurado, citas, tokens y latencia, y reembolsa créditos en `harness.credit_ledger` ante fallos internos.
- **API `FastAPI` desacoplada (`services/api/ecommerce_ontology_api/main.py`):**
  - Autenticación vía `AuthPort` (`LocalHeaderAuthProvider` por headers `X-Ontology-Role`/`X-Ontology-Store`, preparada para `EntraIdAuthProvider` JWT en Azure).
  - Endpoints implementados: `GET /health`, `GET /` (interfaz web de demo), `GET /api/cuts`, `POST /api/queries` (con `idempotency_key` y reserva de crédito), `GET /api/queries/{job_id}`, `GET /api/queries/{job_id}/stream` (**SSE**), `GET /api/evidence/{evidence_id}?cut_t=...` (resolución de evidencia saneada `PROV-O` con revalidación estricta de rol y corte), `POST/GET /api/proposals`, `POST /api/proposals/{id}/decision` y `GET /api/audit/denials`.
- **Interfaz Web de demostración (`services/api/web/index.html`):**
  - Selector de `rol`, `corte (14:00 / 18:30 UTC)`, `modo (ontologia / text_to_sql)`, `proveedor LLM`, botones de casos preconfigurados, streaming SSE en vivo de herramientas/eventos, métricas estructuradas y citas `PROV-O` clickeables.
- **Contenedores completos en Podman (`compose.yaml` + 3 `Dockerfile` + `.dockerignore`):**
  - Construidas las 3 imágenes (`ecommerce-ontology-pipeline:local`, `ecommerce-ontology-api:local`, `ecommerce-ontology-worker:local`) y levantados `ecommerce-ontology-azurite`, `ecommerce-ontology-postgres`, `ecommerce-ontology-api` (`http://127.0.0.1:8000`) y `ecommerce-ontology-worker` con volúmenes nombrados (`azuritedata`, `pgdata`) y cero secretos embebidos.

## 2. Archivos creados o modificados
- `app/services/worker/ecommerce_ontology_worker/queue_worker.py`
- `app/services/worker/ecommerce_ontology_worker/cli.py`, `services/worker/Dockerfile`
- `app/services/api/ecommerce_ontology_api/main.py`
- `app/services/api/web/index.html`
- `app/services/api/Dockerfile`
- `app/compose.yaml`, `app/.dockerignore`
- `app/tests/test_bloque_04_e2e.py`

## 3. Evidencia de pruebas y compuerta de aceptación (Gate 4 + Regresión final 27/27)

```text
$ podman images --format "{{.Repository}}:{{.Tag}} {{.ID}} {{.Size}}" | Select-String "ecommerce_ontology"
localhost/ecommerce-ontology-worker:local 63b19e8a9aaf 657 MB
localhost/ecommerce-ontology-api:local bbb5d8c93a4e 657 MB
localhost/ecommerce-ontology-pipeline:local a9c59c960714 657 MB

$ podman ps
CONTAINER ID  IMAGE                                           COMMAND               CREATED         STATUS                   PORTS                                                           NAMES
74c5cb6e725b  mcr.microsoft.com/azure-storage/azurite:3.33.0  azurite-blob --bl...  40 minutes ago  Up 40 minutes (healthy)  0.0.0.0:10000->10000/tcp, :::10000->10000/tcp, 10001-10002/tcp  ecommerce-ontology-azurite
2a4faa939124  docker.io/library/postgres:16-alpine            postgres              40 minutes ago  Up 40 minutes (healthy)  0.0.0.0:5432->5432/tcp, :::5432->5432/tcp                       ecommerce-ontology-postgres
b170353d7382  localhost/ecommerce-ontology-api:local                    uvicorn ecommerce_ontology_...  3 minutes ago   Up 3 minutes (healthy)   0.0.0.0:8000->8000/tcp, :::8000->8000/tcp                       ecommerce-ontology-api
03cdcd86646f  localhost/ecommerce-ontology-worker:local                 serve-worker          29 seconds ago  Up 28 seconds                                                                            ecommerce-ontology-worker

$ cd app && uv run pytest -v
tests/test_bloque_01_pipeline.py::test_01_bronze_azurite_and_postgres_no_expected_json PASSED [  3%]
tests/test_bloque_01_pipeline.py::test_02_cut_1400_v001_metrics_and_no_future_leak PASSED [  7%]
tests/test_bloque_01_pipeline.py::test_03_cut_1830_v001_metrics_and_provo_citations PASSED [ 11%]
tests/test_bloque_01_pipeline.py::test_04_immutability_and_idempotency PASSED [ 14%]
tests/test_bloque_01_pipeline.py::test_05_negative_shacl_blocks_invalid_revisions PASSED [ 18%]
tests/test_bloque_01_pipeline.py::test_06_sql_sparql_consistency_and_zero_rate_guard PASSED [ 22%]
tests/test_bloque_02_harness.py::test_01_ontologia_case1_both_cuts_exact_and_no_leak PASSED [ 25%]
tests/test_bloque_02_harness.py::test_02_evaluation_gate_dual_ab_text_to_sql_vs_ontologia PASSED [ 29%]
tests/test_bloque_02_harness.py::test_03_access_control_denials_and_postgres_audit PASSED [ 33%]
tests/test_bloque_02_harness.py::test_04_model_factory_switches_providers_by_env PASSED [ 37%]
tests/test_bloque_02_harness.py::test_05_v001_scenario_simulation_marked_as_projection PASSED [ 40%]
tests/test_bloque_03a_casos.py::test_01_case2_late_shopify_refund_bitemporal_isolation PASSED [ 44%]
tests/test_bloque_03a_casos.py::test_02_case3_buen_fin_mx_2025_vs_2026_exact_to_the_cent PASSED [ 48%]
tests/test_bloque_03a_casos.py::test_03_case4_cash_due_date_vs_amazon_mx_estimate_and_rbac PASSED [ 51%]
tests/test_bloque_03a_casos.py::test_04_case5_po00663_two_invoices_93720_never_deduplicated PASSED [ 55%]
tests/test_bloque_03a_casos.py::test_05_negative_shacl_cases_3a_rules PASSED [ 59%]
tests/test_bloque_03b_casos.py::test_01_case6_meta_reconciliation_return_freight_and_support_lens PASSED [ 62%]
tests/test_bloque_03b_casos.py::test_02_case7_v076_aged_stock_and_24pct_policy_simulator PASSED [ 66%]
tests/test_bloque_03b_casos.py::test_03_case8_three_pl_audit_exact_and_rbac PASSED [ 70%]
tests/test_bloque_03b_casos.py::test_04_case9_mobile_cro_funnel_and_v001_v005_upsell PASSED [ 74%]
tests/test_bloque_03b_casos.py::test_05_full_evaluation_gate_all_8_controls_and_16_questions PASSED [ 77%]
tests/test_bloque_03b_casos.py::test_06_negative_shacl_cases_3b_rules PASSED [ 81%]
tests/test_bloque_04_e2e.py::test_01_health_ui_and_published_cuts PASSED [ 85%]
tests/test_bloque_04_e2e.py::test_02_e2e_compras_v001_both_cuts_sse_and_evidence_revalidation PASSED [ 88%]
tests/test_bloque_04_e2e.py::test_03_e2e_finanzas_buen_fin_and_3pl_audit PASSED [ 92%]
tests/test_bloque_04_e2e.py::test_04_e2e_soporte_allowed_and_audited_denials PASSED [ 96%]
tests/test_bloque_04_e2e.py::test_05_e2e_proposals_lifecycle_and_zero_hardcoded_secrets PASSED [100%]
================= 27 passed, 85 warnings in 136.67s (0:02:16) =================
```

## 4. Checklist de criterios de aceptación de SPEC.md
- [x] `podman-compose up -d` levanta `azurite`, `postgres`, `api` y `worker` sanos (`http://127.0.0.1:8000/health` → `200 ok`).
- [x] Flujo E2E completo desde HTTP/SSE/UI: Compras en ambos cortes (`14:00` y `18:30 UTC`) con revalidación `PROV-O` (`200` en `18:30`, `403` en `14:00` y `403` para `Soporte`), Finanzas (Buen Fin MX y Auditoría 3PL), Soporte permitido (`61000042265`), denegaciones auditadas (`Soporte`/`Marketing` intentando leer COGS/QuickBooks) y ciclo de aprobación humana de propuestas.
- [x] Cero secretos hardcodeados y checklist de migración a Azure (`podman build` de las 3 imágenes + configuración 100% por variables de entorno) verificado.

## 5. Notas para migración a Azure y activación de LLM real
- **Para correr contra un LLM real sin cambiar código:** crear `app/.env` desde `.env.example` y establecer:
  - **Azure AI Foundry (principal):** `LLM_PROVIDER=azure_foundry`, `AZURE_FOUNDRY_ENDPOINT`, `AZURE_FOUNDRY_API_KEY`, `AZURE_FOUNDRY_DEPLOYMENT`
  - **O Google Vertex AI:** `LLM_PROVIDER=vertex`, `VERTEX_PROJECT_ID`, `VERTEX_LOCATION`, `VERTEX_MODEL`
  - **O Vercel AI Gateway:** `LLM_PROVIDER=vercel`, `VERCEL_AI_GATEWAY_API_KEY`, `VERCEL_AI_GATEWAY_MODEL`
- **Para migrar a Azure Container Apps:** reemplazar `AZURE_STORAGE_CONNECTION_STRING` (Azure Blob Storage), `DATABASE_URL` (Azure PostgreSQL Flexible Server), `AUTH_MODE=entra_id` y publicar las 3 imágenes (`ecommerce-ontology-pipeline`, `ecommerce-ontology-api`, `ecommerce-ontology-worker`) en Azure Container Registry.
