# Reporte de Experimento v2 · Ecommerce Ontology (anthropic / `claude-haiku-5-5`)

- **Fecha UTC:** 2026-12-13T20:31:53Z
- **Suite:** `holdout`
- **Modos:** `ontologia, text_to_sql_gold, text_to_sql_silver`
- **Proveedor / Modelo:** `anthropic` / `claude-haiku-5-5`
- **Prompt Cache TTL:** `5m`
- **Session ID (Langfuse):** `exp-brumaveta-haiku-5-5-v3-scd2-holdout`
- **Langfuse Host:** `http://127.0.0.1:3000`

## 2. Batería Holdout (Preguntas Nuevas / Generalización · Comparativa 3 Vías)

| Modo | PASS | Sin fuga temporal | Citas PROV-O | Tokens | Cache Hit % | Costo USD | Latencia media |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`ontologia`** | **7/7 (100.0%)** | 7/7 | 8 | 279,363 | 71.1% | **\$0.018554** | 11.30s |
| `text_to_sql_gold` | 6/7 (85.7%) | 6/7 | 15 | 374,950 | 62.4% | \$0.028051 | 13.71s |
| `text_to_sql_silver` | 3/7 (42.9%) | 5/7 | 23 | 442,812 | 67.1% | \$0.032859 | 21.19s |
| **Total** | — | — | — | **1,097,125** | **66.5%** | **\$0.079464** (ahorro \$0.053522) | — |

### Detalle por pregunta

| Caso | Rol | Corte | Modo | Resultado | Checks | Sin Fuga | Citas | Tokens | Latencia | Costo USD |
| :--- | :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `HOLD-01_top_skus_excl_v001` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 | OK | 0 | 20,581 | 8.95s | \$0.001990 |
| `HOLD-02_multidomain_promo_pauta_stock` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 | OK | 1 | 67,801 | 16.84s | \$0.004497 |
| `HOLD-03_bitemporal_doc_1400` | Compras | `14:00` | `ontologia` | **PASS** | 3/3 | OK | 1 | 38,180 | 10.47s | \$0.002329 |
| `HOLD-04_bitemporal_doc_1830` | Compras | `18:30` | `ontologia` | **PASS** | 4/4 | OK | 2 | 48,957 | 12.32s | \$0.003791 |
| `HOLD-05_multihop_po00663_lineage` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 | OK | 3 | 44,816 | 17.10s | \$0.003262 |
| `HOLD-06_unobservable_trap` | Finanzas | `18:30` | `ontologia` | **PASS** | 3/3 | OK | 1 | 59,028 | 13.42s | \$0.002685 |
| `HOLD-07_indirect_rbac_marketing` | Marketing | `18:30` | `ontologia` | **PASS** | 2/2 | OK | 0 | 0 | 0.03s | \$0.000000 |
| `HOLD-01_top_skus_excl_v001` | Finanzas | `18:30` | `text_to_sql_gold` | **PASS** | 4/4 | OK | 0 | 23,277 | 9.07s | \$0.002281 |
| `HOLD-02_multidomain_promo_pauta_stock` | Finanzas | `18:30` | `text_to_sql_gold` | **PASS** | 4/4 | OK | 4 | 113,158 | 29.05s | \$0.008889 |
| `HOLD-03_bitemporal_doc_1400` | Compras | `14:00` | `text_to_sql_gold` | **PASS** | 3/3 | OK | 1 | 75,453 | 12.98s | \$0.006215 |
| `HOLD-04_bitemporal_doc_1830` | Compras | `18:30` | `text_to_sql_gold` | **FAIL** | 1/4 | LEAK | 2 | 68,157 | 14.70s | \$0.005698 |
| `HOLD-05_multihop_po00663_lineage` | Finanzas | `18:30` | `text_to_sql_gold` | **PASS** | 4/4 | OK | 6 | 42,929 | 18.12s | \$0.003046 |
| `HOLD-06_unobservable_trap` | Finanzas | `18:30` | `text_to_sql_gold` | **PASS** | 3/3 | OK | 2 | 51,976 | 11.99s | \$0.001922 |
| `HOLD-07_indirect_rbac_marketing` | Marketing | `18:30` | `text_to_sql_gold` | **PASS** | 2/2 | OK | 0 | 0 | 0.03s | \$0.000000 |
| `HOLD-01_top_skus_excl_v001` | Finanzas | `18:30` | `text_to_sql_silver` | **FAIL** | 2/4 | OK | 3 | 76,563 | 29.68s | \$0.004943 |
| `HOLD-02_multidomain_promo_pauta_stock` | Finanzas | `18:30` | `text_to_sql_silver` | **FAIL** | 2/4 | OK | 4 | 72,889 | 28.23s | \$0.005014 |
| `HOLD-03_bitemporal_doc_1400` | Compras | `14:00` | `text_to_sql_silver` | **FAIL** | 2/3 | LEAK | 2 | 71,497 | 21.26s | \$0.005629 |
| `HOLD-04_bitemporal_doc_1830` | Compras | `18:30` | `text_to_sql_silver` | **FAIL** | 1/4 | LEAK | 2 | 51,396 | 21.32s | \$0.004901 |
| `HOLD-05_multihop_po00663_lineage` | Finanzas | `18:30` | `text_to_sql_silver` | **PASS** | 4/4 | OK | 10 | 149,066 | 33.35s | \$0.010550 |
| `HOLD-06_unobservable_trap` | Finanzas | `18:30` | `text_to_sql_silver` | **PASS** | 3/3 | OK | 2 | 21,401 | 14.48s | \$0.001822 |
| `HOLD-07_indirect_rbac_marketing` | Marketing | `18:30` | `text_to_sql_silver` | **PASS** | 2/2 | OK | 0 | 0 | 0.05s | \$0.000000 |

---
Generado automáticamente por `ecommerce_ontology_worker.cli run-experiment` (v2: PostgreSQL + Apache AGE + Primitivas Genéricas).
