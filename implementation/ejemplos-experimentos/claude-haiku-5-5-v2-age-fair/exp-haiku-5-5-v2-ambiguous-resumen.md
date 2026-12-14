# Reporte de Experimento v2 · Ecommerce Ontology (anthropic / `claude-haiku-5-5`)

- **Fecha UTC:** 2026-12-13T17:52:53Z
- **Suite:** `ambiguous`
- **Modos:** `ontologia, text_to_sql_gold, text_to_sql_silver`
- **Proveedor / Modelo:** `anthropic` / `claude-haiku-5-5`
- **Prompt Cache TTL:** `5m`
- **Session ID (Langfuse):** `exp-brumaveta-haiku-5-5-v2-zero-spoiler-ambiguous`
- **Langfuse Host:** `http://127.0.0.1:3000`

## 1. Batería de Preguntas Ambiguas Estilo Fundador (Comparativa 3 Vías)

| Modo | PASS | Sin fuga temporal | Citas PROV-O | Tokens | Cache Hit % | Costo USD | Latencia media |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`ontologia`** | **5/9 (55.6%)** | 8/9 | 11 | 630,671 | 73.0% | **\$0.041756** | 20.30s |
| `text_to_sql_gold` | 4/9 (44.4%) | 9/9 | 19 | 377,934 | 56.4% | \$0.036661 | 17.05s |
| `text_to_sql_silver` | 0/9 (0.0%) | 6/9 | 26 | 412,869 | 69.4% | \$0.035338 | 23.70s |
| **Total** | — | — | — | **1,421,474** | **67.6%** | **\$0.113755** (ahorro \$0.069545) | — |

### Detalle por pregunta

| Caso | Rol | Corte | Modo | Resultado | Checks | Sin Fuga | Citas | Tokens | Latencia | Costo USD |
| :--- | :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `AMB-01_negocio_general` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 | OK | 2 | 73,842 | 31.11s | \$0.005742 |
| `AMB-02_pauta_ventas` | Marketing | `18:30` | `ontologia` | **FAIL** | 3/4 | OK | 0 | 15,024 | 15.93s | \$0.002634 |
| `AMB-03_riesgo_agotamiento` | Compras | `14:00` | `ontologia` | **FAIL** | 4/5 | OK | 1 | 138,338 | 30.67s | \$0.008308 |
| `AMB-03_riesgo_agotamiento` | Compras | `18:30` | `ontologia` | **PASS** | 5/5 | OK | 2 | 131,729 | 27.47s | \$0.007685 |
| `AMB-04_margen_mexico` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 | OK | 3 | 95,548 | 22.66s | \$0.005533 |
| `AMB-05_caja_vencimientos` | Finanzas | `18:30` | `ontologia` | **FAIL** | 3/4 | OK | 0 | 25,258 | 9.91s | \$0.001721 |
| `AMB-06_sobrecobros_bodega` | Finanzas | `14:00` | `ontologia` | **PASS** | 4/4 | OK | 1 | 41,090 | 12.10s | \$0.003547 |
| `AMB-07_conversion_celular_upsell` | Marketing | `14:00` | `ontologia` | **PASS** | 4/4 | OK | 1 | 27,544 | 13.13s | \$0.002091 |
| `AMB-08_inventario_parado` | Finanzas | `18:30` | `ontologia` | **FAIL** | 3/4 | LEAK | 1 | 82,298 | 19.73s | \$0.004495 |
| `AMB-01_negocio_general` | Finanzas | `18:30` | `text_to_sql_gold` | **FAIL** | 3/4 | OK | 2 | 27,420 | 13.53s | \$0.003336 |
| `AMB-02_pauta_ventas` | Marketing | `18:30` | `text_to_sql_gold` | **FAIL** | 3/4 | OK | 0 | 13,022 | 13.04s | \$0.002099 |
| `AMB-03_riesgo_agotamiento` | Compras | `14:00` | `text_to_sql_gold` | **FAIL** | 4/5 | OK | 2 | 69,270 | 20.79s | \$0.005215 |
| `AMB-03_riesgo_agotamiento` | Compras | `18:30` | `text_to_sql_gold` | **FAIL** | 4/5 | OK | 5 | 117,876 | 29.47s | \$0.009760 |
| `AMB-04_margen_mexico` | Finanzas | `18:30` | `text_to_sql_gold` | **PASS** | 4/4 | OK | 2 | 23,449 | 12.04s | \$0.001532 |
| `AMB-05_caja_vencimientos` | Finanzas | `18:30` | `text_to_sql_gold` | **PASS** | 4/4 | OK | 1 | 22,566 | 9.90s | \$0.001264 |
| `AMB-06_sobrecobros_bodega` | Finanzas | `14:00` | `text_to_sql_gold` | **PASS** | 4/4 | OK | 2 | 23,305 | 11.31s | \$0.002577 |
| `AMB-07_conversion_celular_upsell` | Marketing | `14:00` | `text_to_sql_gold` | **PASS** | 4/4 | OK | 2 | 12,395 | 12.77s | \$0.002070 |
| `AMB-08_inventario_parado` | Finanzas | `18:30` | `text_to_sql_gold` | **FAIL** | 3/4 | OK | 3 | 68,631 | 30.58s | \$0.008808 |
| `AMB-01_negocio_general` | Finanzas | `18:30` | `text_to_sql_silver` | **FAIL** | 2/4 | OK | 5 | 60,196 | 29.39s | \$0.005336 |
| `AMB-02_pauta_ventas` | Marketing | `18:30` | `text_to_sql_silver` | **FAIL** | 2/4 | OK | 3 | 57,871 | 28.68s | \$0.004325 |
| `AMB-03_riesgo_agotamiento` | Compras | `14:00` | `text_to_sql_silver` | **FAIL** | 2/5 | LEAK | 3 | 52,482 | 26.88s | \$0.005590 |
| `AMB-03_riesgo_agotamiento` | Compras | `18:30` | `text_to_sql_silver` | **FAIL** | 3/5 | OK | 7 | 81,606 | 31.59s | \$0.006499 |
| `AMB-04_margen_mexico` | Finanzas | `18:30` | `text_to_sql_silver` | **FAIL** | 1/4 | OK | 3 | 46,695 | 29.54s | \$0.004388 |
| `AMB-05_caja_vencimientos` | Finanzas | `18:30` | `text_to_sql_silver` | **FAIL** | 0/4 | LEAK | 0 | 2,322 | 3.02s | \$0.000250 |
| `AMB-06_sobrecobros_bodega` | Finanzas | `14:00` | `text_to_sql_silver` | **FAIL** | 0/4 | LEAK | 0 | 0 | 18.25s | \$0.000000 |
| `AMB-07_conversion_celular_upsell` | Marketing | `14:00` | `text_to_sql_silver` | **FAIL** | 1/4 | OK | 2 | 23,560 | 16.59s | \$0.002539 |
| `AMB-08_inventario_parado` | Finanzas | `18:30` | `text_to_sql_silver` | **FAIL** | 2/4 | OK | 3 | 88,137 | 29.39s | \$0.006411 |

---
Generado automáticamente por `ecommerce_ontology_worker.cli run-experiment` (v2: PostgreSQL + Apache AGE + Primitivas Genéricas).
