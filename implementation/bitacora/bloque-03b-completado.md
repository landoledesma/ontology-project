# Cierre del Bloque 3B · Ampliación Casos 6–9 (Meta/Soporte, `V-076`, Auditoría 3PL, CRO móvil)

- **Fecha:** 2026-12-07
- **Responsable / Agente:** Antigravity (ejecución autónoma `/goal` con skill `poc-brumaveta`)
- **Estado:** COMPLETADO
- **Validación del bloque anterior:** Regresión acumulada Bloques 1 + 2 + 3A + 3B → `22 passed in 117.93s` (6/6 Bloque 1 + 5/5 Bloque 2 + 5/5 Bloque 3A + 6/6 Bloque 3B).

## 1. Resumen de lo implementado
- **Silver Casos 6–9 (`services/pipeline/ecommerce_ontology_pipeline/silver_cases_3b.py`):**
  - 6 nuevas tablas Parquet en `silver`: `crm_order_segments`, `support_tickets` (`188` tickets incluyendo `TKT-00184` y `TKT-00188` del delta), `amazon_item_review_topics`, `operations_3pl_rate_card`, `analytics_store_funnel_daily` (con validación de monotonicidad `pdp_views >= add_to_cart >= begin_checkout >= purchases >= 0`) y `fulfillment_inventory_snapshots`.
- **Gold `dbt-duckdb` Casos 6–9 (`services/pipeline/dbt_project/models/gold/cases_3b/`):**
  - `gold_conciliacion_meta_nov.sql`: cuadra `META-2026-11` al centavo (`meta-us USD 1,348.70` + `meta-mx USD 2,022.44` = `USD 3,371.14` vs. `BILL-01557`, diferencia = `0`).
  - `gold_eventos_devolucion_cuts.sql`: separa flete de retorno (`USD 7.35`), reembolso y reincorporación física solo en el corte `18:30` (`RET-81000004668` = `esperado` vs. `RET-81000004472` = `revisar_excepcion`, tránsito `5` días dentro de SLA `4–8` días, segmento `reseller`).
  - `gold_consulta_soporte_pedido_cuts.sql`: lente de solo lectura para rol **`Soporte`** sin campos financieros (`COGS`, margen, QuickBooks).
  - `gold_stock_envejecido_cuts.sql`: `V-076` con `284` (`3PL-US`) + `238` (`FBA-US`) = `522` uds (`USD 9,829.26`), último despacho `2026-10-18`, cobertura `'sin ritmo observable'`.
  - `gold_auditoria_3pl_lineas.sql` y `gold_auditoria_3pl_resumen.sql`: detecta **`64` líneas disputables / `USD 258.60`** (`58` `oversize_weight_surcharge` = `USD 243.60` con peso máx. `167 g <= 300 g` + `6` `cancelled_order_pick_fee` = `USD 15.00`).
  - `gold_embudo_cro_movil.sql` y `gold_afinidad_poscompra_v001.sql`: `P-01` móvil `3.35 %` (`0.68 %` conv.) vs. escritorio `11.00 %` (`3.52 %`) y pares móvil `8.55 %` (`1.72 %`), y principal complemento poscompra `V-001 -> V-005` (*Collar Albor*) en **`175`** pedidos compartidos.
- **Ontología + SHACL + PROV-O (`ontologia.ttl`, `restricciones.ttl`, `ontology_cases_3b.py`):**
  - Nuevas clases (`CargoFleteRetorno`, `TicketSoporte`, `PoliticaOperativa`, `PoliticaComercial`, `Tarifario3PL`, `DisputaCargo3PL`, `HipotesisExperimento`) y restricciones bloqueantes `pySHACL` (impide confundir flete de retorno con reembolso, exige monto `> 0` y estado explícito en disputas 3PL, y exige `requiereAprobacionHumana = true` en hipótesis CRO).
- **Harness + `EvaluationGate` completo (`handlers_3b.py`, `eval_gate.py`, `glossary/evontology_v1.json` v3.0.0):**
  - `run_evaluation_gate_full()` verifica los **8 casos de control** contra `expected.json` (9/9 validaciones ontológicas en verde) y ejecuta las **16 preguntas** de `preguntas.md` (16/16 en verde).

## 2. Archivos creados o modificados
- `app/services/pipeline/ecommerce_ontology_pipeline/{silver_cases_3b.py,ontology_cases_3b.py,gold.py,ontology.py,cli.py}`
- `app/services/pipeline/dbt_project/models/gold/cases_3b/*.sql` (8 modelos)
- `app/services/pipeline/ontology/{ontologia.ttl,restricciones.ttl}`
- `app/services/worker/ecommerce_ontology_worker/{handlers_3b.py,agent.py,eval_gate.py,cli.py}`
- `app/services/worker/glossary/evontology_v1.json`
- `app/tests/test_bloque_03b_casos.py`

## 3. Evidencia de pruebas y compuerta de aceptación (Gate 3B + Regresión completa 1+2+3A+3B)

```text
$ cd app && uv run pytest -v
tests/test_bloque_01_pipeline.py::test_01_bronze_azurite_and_postgres_no_expected_json PASSED [  4%]
tests/test_bloque_01_pipeline.py::test_02_cut_1400_v001_metrics_and_no_future_leak PASSED [  9%]
tests/test_bloque_01_pipeline.py::test_03_cut_1830_v001_metrics_and_provo_citations PASSED [ 13%]
tests/test_bloque_01_pipeline.py::test_04_immutability_and_idempotency PASSED [ 18%]
tests/test_bloque_01_pipeline.py::test_05_negative_shacl_blocks_invalid_revisions PASSED [ 22%]
tests/test_bloque_01_pipeline.py::test_06_sql_sparql_consistency_and_zero_rate_guard PASSED [ 27%]
tests/test_bloque_02_harness.py::test_01_ontologia_case1_both_cuts_exact_and_no_leak PASSED [ 31%]
tests/test_bloque_02_harness.py::test_02_evaluation_gate_dual_ab_text_to_sql_vs_ontologia PASSED [ 36%]
tests/test_bloque_02_harness.py::test_03_access_control_denials_and_postgres_audit PASSED [ 40%]
tests/test_bloque_02_harness.py::test_04_model_factory_switches_providers_by_env PASSED [ 45%]
tests/test_bloque_02_harness.py::test_05_v001_scenario_simulation_marked_as_projection PASSED [ 50%]
tests/test_bloque_03a_casos.py::test_01_case2_late_shopify_refund_bitemporal_isolation PASSED [ 54%]
tests/test_bloque_03a_casos.py::test_02_case3_buen_fin_mx_2025_vs_2026_exact_to_the_cent PASSED [ 59%]
tests/test_bloque_03a_casos.py::test_03_case4_cash_due_date_vs_amazon_mx_estimate_and_rbac PASSED [ 63%]
tests/test_bloque_03a_casos.py::test_04_case5_po00663_two_invoices_93720_never_deduplicated PASSED [ 68%]
tests/test_bloque_03a_casos.py::test_05_negative_shacl_cases_3a_rules PASSED [ 72%]
tests/test_bloque_03b_casos.py::test_01_case6_meta_reconciliation_return_freight_and_support_lens PASSED [ 77%]
tests/test_bloque_03b_casos.py::test_02_case7_v076_aged_stock_and_24pct_policy_simulator PASSED [ 81%]
tests/test_bloque_03b_casos.py::test_03_case8_three_pl_audit_exact_and_rbac PASSED [ 86%]
tests/test_bloque_03b_casos.py::test_04_case9_mobile_cro_funnel_and_v001_v005_upsell PASSED [ 90%]
tests/test_bloque_03b_casos.py::test_05_full_evaluation_gate_all_8_controls_and_16_questions PASSED [ 95%]
tests/test_bloque_03b_casos.py::test_06_negative_shacl_cases_3b_rules PASSED [100%]
================= 22 passed, 85 warnings in 117.93s (0:01:57) =================
```

## 4. Checklist de criterios de aceptación de SPEC.md
- [x] Caso 6: `META-2026-11` (`USD 3,371.14`), fletes `USD 7.35` (`RET-81000004668` esperado vs. `RET-81000004472` revisión de excepción) y lente de solo lectura `Soporte` bloqueando COGS/margen/QuickBooks.
- [x] Caso 7: `V-076` stock envejecido (`284` + `238` = `522` uds, `USD 9,829.26`) + `ScenarioSimulator` respetando piso `24 %` (`promotion_policy.md`) con salidas marcadas explícitamente como proyección.
- [x] Caso 8: Auditoría 3PL (`64` líneas disputables / `USD 258.60`: `58` sobrepeso `USD 243.60` con peso máx. `167 g <= 300 g` + `6` cancelados `USD 15.00`); bloqueo a `Marketing` y `Soporte`.
- [x] Caso 9: Embudo móvil `SHOP-US` (`P-01` `3.35 %` vs. `11.00 %` escritorio y `8.55 %` pares móvil) y complemento poscompra `V-001 -> V-005` (`175` pedidos compartidos).
- [x] `EvaluationGate` completo pasando sobre los 8 casos de control y las 16 preguntas de `preguntas.md`.

## 5. Desviaciones, notas técnicas o pendientes para el siguiente bloque
- Nota de integridad de datos (Caso 9): El extracto crudo `shopify/orders_bulk` (GraphQL) no exporta el campo `reason` en `refunds[]` (mientras `support/tickets` expone la muestra 1-de-17 de tickets con `category = size_fit` y `amazon/item_review_topics` expone `Fit and sizing`), por lo que el pipeline reporta únicamente hechos observables sin inventar atributos ausentes.
- **Siguiente paso:** Iniciar Bloque 4 (API `FastAPI` + Worker en cola PostgreSQL + Contenedores Podman + Demo Web/SSE + Gate 4 E2E).
