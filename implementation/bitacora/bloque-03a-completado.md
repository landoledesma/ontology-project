# Cierre del Bloque 3A · Ampliación Casos 2–5 (Shopify bitemporal, Buen Fin MX, Caja, `PO-00663`)

- **Fecha:** 2026-12-07
- **Responsable / Agente:** Antigravity (ejecución autónoma `/goal` con skill `poc-brumaveta`)
- **Estado:** COMPLETADO
- **Validación del bloque anterior:** Regresión completa Bloques 1 + 2 + 3A → `16 passed in 83.12s` (6/6 Bloque 1 + 5/5 Bloque 2 + 5/5 Bloque 3A).

## 1. Resumen de lo implementado
- **Silver Casos 2–5 (`services/pipeline/ecommerce_ontology_pipeline/silver_cases_3a.py`):**
  - Lectura concurrente desde Azurite `bronze` y publicación de 15 tablas Parquet bitemporales en `silver`: `operations_fx`, `shopify_orders`, `shopify_order_lines`, `shopify_refunds`, `shopify_balance_transactions`, `amazon_orders`, `amazon_order_lines`, `amazon_financial_transactions` (conversión FX diaria por evento), `amazon_fba_returns`, `fulfillment_shipments`, `fulfillment_shipping_invoices`, `fulfillment_carrier_surcharges`, `fulfillment_import_charges`, `ads_daily_spend` (Meta + Google unificado al FX diario), `operations_receipts`, `operations_settlement_estimates`, `quickbooks_bills`, `quickbooks_bill_payments` y `quickbooks_balance_sheet`.
- **Gold `dbt-duckdb` Casos 2–5 (`services/pipeline/dbt_project/models/gold/cases_3a/`):**
  - `gold_reembolsos_shopify_cuts.sql` (Caso 2: reembolso `81000004668` solo visible en `18:30 UTC`, `14:00 UTC` intacto).
  - `gold_buen_fin_mx_topline.sql` y `gold_buen_fin_mx_cohorts.sql` (Caso 3: 2025 `USD 22,971.34` vs. 2026 `USD 19,214.54` exactos al centavo, recargo `USD 1,824.00` separado sin prorrateo).
  - `gold_caja_tesoreria_cuts.sql` (Caso 4: saldo `Checking 100`, `BILL-01608` vence `2026-11-25` vs. `amazon-mx` estimado `2026-11-27T15:00:00Z` marcado `is_estimate = true`).
  - `gold_conciliacion_po_facturas_cuts.sql` (Caso 5: `PO-00663` con `R-00706`/`BILL-00706` y `R-00712`/`BILL-00712` de `USD 937.20` sin deduplicar; saldo de `BILL-00712` pasa de `937.20` a `0.00` mediante `BP-BILL-00712`).
- **Ontología + SHACL + PROV-O (`ontologia.ttl`, `restricciones.ttl`, `ontology_cases_3a.py`):**
  - Clases acumulativas (`Pedido`, `Reembolso`, `RecargoRuta`, `FacturaProveedor`, `PagoFactura`, `EstimacionLiquidacion`, `Recepcion`, `CuentaContable`) y formas `pySHACL` bloqueantes (prohíbe vincular `RecargoRuta` a un `Pedido` individual y prohíbe clasificar `EstimacionLiquidacion` como `DepositoBancario`).
- **Harness (`handlers_3a.py`, `glossary/evontology_v1.json` v2.0.0):**
  - Manejadores de métricas Gold y SPARQL por corte para los Casos 2–5, control de acceso estricto por rol (bloqueo de `Marketing` y `Soporte` en Casos 4 y 5).

## 2. Archivos creados o modificados
- `app/services/pipeline/ecommerce_ontology_pipeline/silver_cases_3a.py`
- `app/services/pipeline/ecommerce_ontology_pipeline/ontology_cases_3a.py`
- `app/services/pipeline/dbt_project/models/gold/cases_3a/*.sql` (5 modelos)
- `app/services/pipeline/ontology/{ontologia.ttl,restricciones.ttl}`
- `app/services/pipeline/ecommerce_ontology_pipeline/{gold.py,ontology.py}`
- `app/services/worker/ecommerce_ontology_worker/{handlers_3a.py,agent.py,model_factory.py,tools.py}`
- `app/services/worker/glossary/evontology_v1.json`
- `app/tests/test_bloque_03a_casos.py`

## 3. Evidencia de pruebas y compuerta de aceptación (Gate 3A + Regresión 1+2+3A)

```text
$ cd app && uv run pytest -v
tests/test_bloque_01_pipeline.py::test_01_bronze_azurite_and_postgres_no_expected_json PASSED [  6%]
tests/test_bloque_01_pipeline.py::test_02_cut_1400_v001_metrics_and_no_future_leak PASSED [ 12%]
tests/test_bloque_01_pipeline.py::test_03_cut_1830_v001_metrics_and_provo_citations PASSED [ 18%]
tests/test_bloque_01_pipeline.py::test_04_immutability_and_idempotency PASSED [ 25%]
tests/test_bloque_01_pipeline.py::test_05_negative_shacl_blocks_invalid_revisions PASSED [ 31%]
tests/test_bloque_01_pipeline.py::test_06_sql_sparql_consistency_and_zero_rate_guard PASSED [ 37%]
tests/test_bloque_02_harness.py::test_01_ontologia_case1_both_cuts_exact_and_no_leak PASSED [ 43%]
tests/test_bloque_02_harness.py::test_02_evaluation_gate_dual_ab_text_to_sql_vs_ontologia PASSED [ 50%]
tests/test_bloque_02_harness.py::test_03_access_control_denials_and_postgres_audit PASSED [ 56%]
tests/test_bloque_02_harness.py::test_04_model_factory_switches_providers_by_env PASSED [ 62%]
tests/test_bloque_02_harness.py::test_05_v001_scenario_simulation_marked_as_projection PASSED [ 68%]
tests/test_bloque_03a_casos.py::test_01_case2_late_shopify_refund_bitemporal_isolation PASSED [ 75%]
tests/test_bloque_03a_casos.py::test_02_case3_buen_fin_mx_2025_vs_2026_exact_to_the_cent PASSED [ 81%]
tests/test_bloque_03a_casos.py::test_03_case4_cash_due_date_vs_amazon_mx_estimate_and_rbac PASSED [ 87%]
tests/test_bloque_03a_casos.py::test_04_case5_po00663_two_invoices_93720_never_deduplicated PASSED [ 93%]
tests/test_bloque_03a_casos.py::test_05_negative_shacl_cases_3a_rules PASSED [100%]
================= 16 passed, 44 warnings in 83.12s (0:01:23) ==================
```

## 4. Checklist de criterios de aceptación de SPEC.md
- [x] Caso 2: Reembolso tardío Shopify `81000004668` (pedido `61000044156`) solo visible a las `18:30`, `14:00` intacto.
- [x] Caso 3: Buen Fin México 2025 (`USD 22,971.34`) vs. 2026 (`USD 19,214.54`) exactos al centavo contra `expected.json`, FX diario, recargo agregado `USD 1,824.00` sin prorrateo y citas a `carrier_invoice.pdf` y `email_3pl_peak_surcharge_sla.md`.
- [x] Caso 4: `BILL-01608` (vence `25 nov`) vs. estimación `amazon-mx` (`27 nov`, `is_estimate = true`) y saldo `Checking 100`; bloqueo auditado a roles `Marketing` y `Soporte`.
- [x] Caso 5: `PO-00663` (`R-00706` y `R-00712`, dos facturas de `USD 937.20` no deduplicadas; `BILL-00712` pasa de `937.20` a `0` vía `BP-BILL-00712`).
- [x] `pySHACL` valida todos los grafos publicados y rechaza violaciones negativas (`RecargoRuta -> Pedido`, `EstimacionLiquidacion` como `DepositoBancario`).

## 5. Desviaciones, notas técnicas o pendientes para el siguiente bloque
- Se sincronizó automáticamente la caché local de Parquet Gold al publicar en Azurite desde `build_gold_dbt` y se evitó colisión de alias en `sql_readonly_query` al coexistir `amazon_order_lines` y `shopify_order_lines`.
- **Siguiente paso:** Iniciar Bloque 3B (Casos 6–9: Meta/Devoluciones/Soporte, `V-076` envejecido, Auditoría 3PL, CRO móvil y `EvaluationGate` completo de 8 casos + 16 preguntas).
