# Reporte de Experimento v2 · Ecommerce Ontology (anthropic / `claude-haiku-5-5`)

- **Fecha UTC:** 2026-12-13T20:43:21Z
- **Suite:** `ambiguous`
- **Modos:** `ontologia, text_to_sql_gold, text_to_sql_silver`
- **Proveedor / Modelo:** `anthropic` / `claude-haiku-5-5`
- **Prompt Cache TTL:** `5m`
- **Session ID (Langfuse):** `exp-brumaveta-haiku-5-5-v3-scd2-ambiguous`
- **Langfuse Host:** `http://127.0.0.1:3000`

## 1. Batería de Preguntas Ambiguas Estilo Fundador (Comparativa 3 Vías)

| Modo | PASS | Sin fuga temporal | Citas PROV-O | Tokens | Cache Hit % | Costo USD | Latencia media |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`ontologia`** | **8/9 (88.9%)** | 9/9 | 12 | 677,882 | 73.4% | **\$0.045614** | 21.80s |
| `text_to_sql_gold` | 5/9 (55.6%) | 9/9 | 20 | 492,595 | 64.6% | \$0.040029 | 18.31s |
| `text_to_sql_silver` | 0/9 (0.0%) | 9/9 | 26 | 472,506 | 70.8% | \$0.041970 | 27.22s |
| **Total** | — | — | — | **1,642,983** | **70.0%** | **\$0.127613** (ahorro \$0.084541) | — |

### Detalle por pregunta

| Caso | Rol | Corte | Modo | Resultado | Checks | Sin Fuga | Citas | Tokens | Latencia | Costo USD |
| :--- | :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `AMB-01_negocio_general` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 | OK | 2 | 109,086 | 25.84s | \$0.007637 |
| `AMB-02_pauta_ventas` | Marketing | `18:30` | `ontologia` | **PASS** | 4/4 | OK | 0 | 16,088 | 14.60s | \$0.002703 |
| `AMB-03_riesgo_agotamiento` | Compras | `14:00` | `ontologia` | **FAIL** | 4/5 | OK | 1 | 153,435 | 30.44s | \$0.007543 |
| `AMB-03_riesgo_agotamiento` | Compras | `18:30` | `ontologia` | **PASS** | 5/5 | OK | 3 | 146,472 | 29.43s | \$0.008753 |
| `AMB-04_margen_mexico` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 | OK | 3 | 65,384 | 28.17s | \$0.004644 |
| `AMB-05_caja_vencimientos` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 | OK | 0 | 25,709 | 11.46s | \$0.001909 |
| `AMB-06_sobrecobros_bodega` | Finanzas | `14:00` | `ontologia` | **PASS** | 4/4 | OK | 1 | 50,008 | 13.20s | \$0.003674 |
| `AMB-07_conversion_celular_upsell` | Marketing | `14:00` | `ontologia` | **PASS** | 4/4 | OK | 1 | 20,075 | 10.33s | \$0.001735 |
| `AMB-08_inventario_parado` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 | OK | 1 | 91,625 | 32.77s | \$0.007016 |
| `AMB-01_negocio_general` | Finanzas | `18:30` | `text_to_sql_gold` | **FAIL** | 3/4 | OK | 0 | 29,941 | 17.96s | \$0.003971 |
| `AMB-02_pauta_ventas` | Marketing | `18:30` | `text_to_sql_gold` | **FAIL** | 3/4 | OK | 1 | 12,867 | 12.00s | \$0.002009 |
| `AMB-03_riesgo_agotamiento` | Compras | `14:00` | `text_to_sql_gold` | **PASS** | 5/5 | OK | 2 | 74,691 | 23.08s | \$0.006852 |
| `AMB-03_riesgo_agotamiento` | Compras | `18:30` | `text_to_sql_gold` | **FAIL** | 4/5 | OK | 5 | 195,368 | 39.74s | \$0.012421 |
| `AMB-04_margen_mexico` | Finanzas | `18:30` | `text_to_sql_gold` | **PASS** | 4/4 | OK | 3 | 24,152 | 13.26s | \$0.001836 |
| `AMB-05_caja_vencimientos` | Finanzas | `18:30` | `text_to_sql_gold` | **PASS** | 4/4 | OK | 1 | 22,591 | 10.66s | \$0.001233 |
| `AMB-06_sobrecobros_bodega` | Finanzas | `14:00` | `text_to_sql_gold` | **PASS** | 4/4 | OK | 2 | 22,958 | 10.65s | \$0.002359 |
| `AMB-07_conversion_celular_upsell` | Marketing | `14:00` | `text_to_sql_gold` | **PASS** | 4/4 | OK | 2 | 12,063 | 11.00s | \$0.001917 |
| `AMB-08_inventario_parado` | Finanzas | `18:30` | `text_to_sql_gold` | **FAIL** | 3/4 | OK | 4 | 97,964 | 26.43s | \$0.007431 |
| `AMB-01_negocio_general` | Finanzas | `18:30` | `text_to_sql_silver` | **FAIL** | 1/4 | OK | 4 | 21,056 | 18.29s | \$0.002781 |
| `AMB-02_pauta_ventas` | Marketing | `18:30` | `text_to_sql_silver` | **FAIL** | 3/4 | OK | 2 | 82,298 | 32.12s | \$0.004819 |
| `AMB-03_riesgo_agotamiento` | Compras | `14:00` | `text_to_sql_silver` | **FAIL** | 3/5 | OK | 3 | 55,877 | 24.99s | \$0.005670 |
| `AMB-03_riesgo_agotamiento` | Compras | `18:30` | `text_to_sql_silver` | **FAIL** | 3/5 | OK | 3 | 63,030 | 30.44s | \$0.005580 |
| `AMB-04_margen_mexico` | Finanzas | `18:30` | `text_to_sql_silver` | **FAIL** | 1/4 | OK | 2 | 44,510 | 30.17s | \$0.004628 |
| `AMB-05_caja_vencimientos` | Finanzas | `18:30` | `text_to_sql_silver` | **FAIL** | 2/4 | OK | 4 | 52,808 | 24.77s | \$0.004773 |
| `AMB-06_sobrecobros_bodega` | Finanzas | `14:00` | `text_to_sql_silver` | **FAIL** | 2/4 | OK | 5 | 56,656 | 25.98s | \$0.004426 |
| `AMB-07_conversion_celular_upsell` | Marketing | `14:00` | `text_to_sql_silver` | **FAIL** | 2/4 | OK | 2 | 24,376 | 18.18s | \$0.002749 |
| `AMB-08_inventario_parado` | Finanzas | `18:30` | `text_to_sql_silver` | **FAIL** | 2/4 | OK | 1 | 71,895 | 40.07s | \$0.006544 |

---
Generado automáticamente por `ecommerce_ontology_worker.cli run-experiment` (v2: PostgreSQL + Apache AGE + Primitivas Genéricas).
