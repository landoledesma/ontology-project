# Reporte de Experimento v2 · Ecommerce Ontology (anthropic / `claude-haiku-5-5`)

- **Fecha UTC:** 2026-12-14T07:53:21Z
- **Suite:** `ambiguous`
- **Modos:** `ontologia, text_to_sql_gold, text_to_sql_silver`
- **Proveedor / Modelo:** `anthropic` / `claude-haiku-5-5`
- **Prompt Cache TTL:** `5m`
- **Session ID (Langfuse):** `exp-brumaveta-haiku-5-5-v3-hermetic-ambiguous`
- **Langfuse Host:** `http://127.0.0.1:3000`

## 1. Batería de Preguntas Ambiguas Estilo Fundador (Comparativa 3 Vías)

| Modo | PASS | Sin fuga temporal | Citas PROV-O | Tokens | Cache Hit % | Costo USD | Latencia media |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`ontologia`** | **7/9 (77.8%)** | 9/9 | 10 | 587,949 | 71.4% | **\$0.040324** | 18.54s |
| `text_to_sql_gold` | 4/9 (44.4%) | 8/9 | 21 | 319,108 | 54.6% | \$0.031828 | 15.00s |
| `text_to_sql_silver` | 0/9 (0.0%) | 8/9 | 30 | 502,435 | 70.4% | \$0.043795 | 27.54s |
| **Total** | — | — | — | **1,409,492** | **67.3%** | **\$0.115947** (ahorro \$0.068166) | — |

### Detalle por pregunta

| Caso | Rol | Corte | Modo | Resultado | Checks | Sin Fuga | Citas | Tokens | Latencia | Costo USD |
| :--- | :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `AMB-01_negocio_general` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 | OK | 0 | 26,603 | 14.27s | \$0.003355 |
| `AMB-02_pauta_ventas` | Marketing | `18:30` | `ontologia` | **FAIL** | 3/4 | OK | 0 | 14,068 | 12.11s | \$0.002155 |
| `AMB-03_riesgo_agotamiento` | Compras | `14:00` | `ontologia` | **PASS** | 5/5 | OK | 1 | 157,290 | 30.59s | \$0.008927 |
| `AMB-03_riesgo_agotamiento` | Compras | `18:30` | `ontologia` | **PASS** | 5/5 | OK | 3 | 133,057 | 30.92s | \$0.008427 |
| `AMB-04_margen_mexico` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 | OK | 3 | 107,297 | 23.62s | \$0.006183 |
| `AMB-05_caja_vencimientos` | Finanzas | `18:30` | `ontologia` | **FAIL** | 2/4 | OK | 0 | 20,832 | 8.37s | \$0.001052 |
| `AMB-06_sobrecobros_bodega` | Finanzas | `14:00` | `ontologia` | **PASS** | 4/4 | OK | 1 | 35,469 | 11.10s | \$0.002820 |
| `AMB-07_conversion_celular_upsell` | Marketing | `14:00` | `ontologia` | **PASS** | 4/4 | OK | 1 | 27,453 | 15.03s | \$0.002030 |
| `AMB-08_inventario_parado` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 | OK | 1 | 65,880 | 20.87s | \$0.005375 |
| `AMB-01_negocio_general` | Finanzas | `18:30` | `text_to_sql_gold` | **FAIL** | 3/4 | OK | 0 | 37,765 | 20.58s | \$0.005160 |
| `AMB-02_pauta_ventas` | Marketing | `18:30` | `text_to_sql_gold` | **FAIL** | 3/4 | OK | 1 | 13,695 | 14.38s | \$0.002355 |
| `AMB-03_riesgo_agotamiento` | Compras | `14:00` | `text_to_sql_gold` | **FAIL** | 4/5 | OK | 2 | 30,120 | 16.44s | \$0.004474 |
| `AMB-03_riesgo_agotamiento` | Compras | `18:30` | `text_to_sql_gold` | **FAIL** | 3/5 | LEAK | 8 | 88,675 | 25.57s | \$0.008477 |
| `AMB-04_margen_mexico` | Finanzas | `18:30` | `text_to_sql_gold` | **PASS** | 4/4 | OK | 3 | 23,938 | 13.34s | \$0.001717 |
| `AMB-05_caja_vencimientos` | Finanzas | `18:30` | `text_to_sql_gold` | **PASS** | 4/4 | OK | 1 | 22,822 | 9.68s | \$0.001295 |
| `AMB-06_sobrecobros_bodega` | Finanzas | `14:00` | `text_to_sql_gold` | **PASS** | 4/4 | OK | 2 | 22,387 | 8.66s | \$0.002239 |
| `AMB-07_conversion_celular_upsell` | Marketing | `14:00` | `text_to_sql_gold` | **PASS** | 4/4 | OK | 2 | 11,895 | 10.29s | \$0.001826 |
| `AMB-08_inventario_parado` | Finanzas | `18:30` | `text_to_sql_gold` | **FAIL** | 2/4 | OK | 2 | 67,811 | 16.04s | \$0.004285 |
| `AMB-01_negocio_general` | Finanzas | `18:30` | `text_to_sql_silver` | **FAIL** | 2/4 | OK | 5 | 23,061 | 21.76s | \$0.003368 |
| `AMB-02_pauta_ventas` | Marketing | `18:30` | `text_to_sql_silver` | **FAIL** | 3/4 | OK | 0 | 77,430 | 29.14s | \$0.005192 |
| `AMB-03_riesgo_agotamiento` | Compras | `14:00` | `text_to_sql_silver` | **FAIL** | 2/5 | LEAK | 4 | 41,942 | 28.23s | \$0.004903 |
| `AMB-03_riesgo_agotamiento` | Compras | `18:30` | `text_to_sql_silver` | **FAIL** | 3/5 | OK | 6 | 83,580 | 30.93s | \$0.007174 |
| `AMB-04_margen_mexico` | Finanzas | `18:30` | `text_to_sql_silver` | **FAIL** | 1/4 | OK | 3 | 38,005 | 28.80s | \$0.004441 |
| `AMB-05_caja_vencimientos` | Finanzas | `18:30` | `text_to_sql_silver` | **FAIL** | 2/4 | OK | 4 | 39,549 | 21.44s | \$0.003865 |
| `AMB-06_sobrecobros_bodega` | Finanzas | `14:00` | `text_to_sql_silver` | **FAIL** | 2/4 | OK | 3 | 66,693 | 32.22s | \$0.005088 |
| `AMB-07_conversion_celular_upsell` | Marketing | `14:00` | `text_to_sql_silver` | **FAIL** | 1/4 | OK | 2 | 17,155 | 19.16s | \$0.002628 |
| `AMB-08_inventario_parado` | Finanzas | `18:30` | `text_to_sql_silver` | **FAIL** | 2/4 | OK | 3 | 115,020 | 36.17s | \$0.007136 |

---
Generado automáticamente por `ecommerce_ontology_worker.cli run-experiment` (v2: PostgreSQL + Apache AGE + Primitivas Genéricas).
