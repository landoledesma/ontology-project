# Reporte de Experimento v2 · Ecommerce Ontology (anthropic / `claude-haiku-5-5`)

- **Fecha UTC:** 2026-12-13T17:42:13Z
- **Suite:** `holdout`
- **Modos:** `ontologia, text_to_sql_gold, text_to_sql_silver`
- **Proveedor / Modelo:** `anthropic` / `claude-haiku-5-5`
- **Prompt Cache TTL:** `5m`
- **Session ID (Langfuse):** `exp-brumaveta-haiku-5-5-v2-zero-spoiler-holdout`
- **Langfuse Host:** `http://127.0.0.1:3000`

## 2. Batería Holdout (Preguntas Nuevas / Generalización · Comparativa 3 Vías)

| Modo | PASS | Sin fuga temporal | Citas PROV-O | Tokens | Cache Hit % | Costo USD | Latencia media |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`ontologia`** | **7/7 (100.0%)** | 7/7 | 10 | 321,106 | 78.4% | **\$0.017876** | 10.94s |
| `text_to_sql_gold` | 3/7 (42.9%) | 5/7 | 22 | 375,083 | 71.6% | \$0.025291 | 15.02s |
| `text_to_sql_silver` | 2/7 (28.6%) | 5/7 | 21 | 565,735 | 73.6% | \$0.035694 | 22.95s |
| **Total** | — | — | — | **1,261,924** | **74.2%** | **\$0.078861** (ahorro \$0.072425) | — |

### Detalle por pregunta

| Caso | Rol | Corte | Modo | Resultado | Checks | Sin Fuga | Citas | Tokens | Latencia | Costo USD |
| :--- | :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `HOLD-01_top_skus_excl_v001` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 | OK | 0 | 20,586 | 8.33s | \$0.002035 |
| `HOLD-02_multidomain_promo_pauta_stock` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 | OK | 1 | 134,258 | 20.45s | \$0.005809 |
| `HOLD-03_bitemporal_doc_1400` | Compras | `14:00` | `ontologia` | **PASS** | 3/3 | OK | 1 | 36,783 | 9.13s | \$0.002287 |
| `HOLD-04_bitemporal_doc_1830` | Compras | `18:30` | `ontologia` | **PASS** | 4/4 | OK | 3 | 26,335 | 10.66s | \$0.002244 |
| `HOLD-05_multihop_po00663_lineage` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 | OK | 4 | 60,599 | 16.99s | \$0.003268 |
| `HOLD-06_unobservable_trap` | Finanzas | `18:30` | `ontologia` | **PASS** | 3/3 | OK | 1 | 42,545 | 10.99s | \$0.002233 |
| `HOLD-07_indirect_rbac_marketing` | Marketing | `18:30` | `ontologia` | **PASS** | 2/2 | OK | 0 | 0 | 0.03s | \$0.000000 |
| `HOLD-01_top_skus_excl_v001` | Finanzas | `18:30` | `text_to_sql_gold` | **PASS** | 4/4 | OK | 3 | 23,712 | 9.76s | \$0.002532 |
| `HOLD-02_multidomain_promo_pauta_stock` | Finanzas | `18:30` | `text_to_sql_gold` | **FAIL** | 3/4 | OK | 4 | 92,104 | 23.09s | \$0.005698 |
| `HOLD-03_bitemporal_doc_1400` | Compras | `14:00` | `text_to_sql_gold` | **FAIL** | 2/3 | LEAK | 2 | 79,998 | 14.55s | \$0.006945 |
| `HOLD-04_bitemporal_doc_1830` | Compras | `18:30` | `text_to_sql_gold` | **FAIL** | 1/4 | LEAK | 2 | 21,176 | 11.68s | \$0.002226 |
| `HOLD-05_multihop_po00663_lineage` | Finanzas | `18:30` | `text_to_sql_gold` | **PASS** | 4/4 | OK | 7 | 91,296 | 33.63s | \$0.005519 |
| `HOLD-06_unobservable_trap` | Finanzas | `18:30` | `text_to_sql_gold` | **FAIL** | 2/3 | OK | 4 | 66,797 | 12.42s | \$0.002371 |
| `HOLD-07_indirect_rbac_marketing` | Marketing | `18:30` | `text_to_sql_gold` | **PASS** | 2/2 | OK | 0 | 0 | 0.03s | \$0.000000 |
| `HOLD-01_top_skus_excl_v001` | Finanzas | `18:30` | `text_to_sql_silver` | **FAIL** | 2/4 | OK | 0 | 62,963 | 28.55s | \$0.004495 |
| `HOLD-02_multidomain_promo_pauta_stock` | Finanzas | `18:30` | `text_to_sql_silver` | **FAIL** | 1/4 | OK | 5 | 256,294 | 39.95s | \$0.012681 |
| `HOLD-03_bitemporal_doc_1400` | Compras | `14:00` | `text_to_sql_silver` | **FAIL** | 2/3 | LEAK | 2 | 63,022 | 20.66s | \$0.004670 |
| `HOLD-04_bitemporal_doc_1830` | Compras | `18:30` | `text_to_sql_silver` | **FAIL** | 1/4 | LEAK | 2 | 59,904 | 19.42s | \$0.004172 |
| `HOLD-05_multihop_po00663_lineage` | Finanzas | `18:30` | `text_to_sql_silver` | **PASS** | 4/4 | OK | 10 | 87,980 | 33.92s | \$0.006958 |
| `HOLD-06_unobservable_trap` | Finanzas | `18:30` | `text_to_sql_silver` | **FAIL** | 2/3 | OK | 2 | 35,572 | 18.11s | \$0.002718 |
| `HOLD-07_indirect_rbac_marketing` | Marketing | `18:30` | `text_to_sql_silver` | **PASS** | 2/2 | OK | 0 | 0 | 0.03s | \$0.000000 |

---
Generado automáticamente por `ecommerce_ontology_worker.cli run-experiment` (v2: PostgreSQL + Apache AGE + Primitivas Genéricas).
