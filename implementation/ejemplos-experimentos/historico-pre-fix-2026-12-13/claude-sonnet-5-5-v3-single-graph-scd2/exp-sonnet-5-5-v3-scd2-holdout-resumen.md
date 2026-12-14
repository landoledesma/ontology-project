# Reporte de Experimento v2 · Ecommerce Ontology (anthropic / `claude-sonnet-5-5`)

- **Fecha UTC:** 2026-12-14T01:00:23Z
- **Suite:** `holdout`
- **Modos:** `ontologia, text_to_sql_gold`
- **Proveedor / Modelo:** `anthropic` / `claude-sonnet-5-5`
- **Prompt Cache TTL:** `5m`
- **Session ID (Langfuse):** `exp-brumaveta-sonnet-5-5-v3-scd2-holdout`
- **Langfuse Host:** `http://127.0.0.1:3000`

## 2. Batería Holdout (Preguntas Nuevas / Generalización · Comparativa 3 Vías)

| Modo | PASS | Sin fuga temporal | Citas PROV-O | Tokens | Cache Hit % | Costo USD | Latencia media |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`ontologia`** | **7/7 (100.0%)** | 7/7 | 12 | 271,754 | 71.7% | **\$0.321886** | 11.87s |
| `text_to_sql_gold` | 3/7 (42.9%) | 4/7 | 15 | 397,602 | 73.3% | \$0.418481 | 13.43s |
| **Total** | — | — | — | **669,356** | **72.6%** | **\$0.740367** (ahorro \$0.800721) | — |

### Detalle por pregunta

| Caso | Rol | Corte | Modo | Resultado | Checks | Sin Fuga | Citas | Tokens | Latencia | Costo USD |
| :--- | :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `HOLD-01_top_skus_excl_v001` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 | OK | 0 | 20,857 | 7.80s | \$0.037677 |
| `HOLD-02_multidomain_promo_pauta_stock` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 | OK | 1 | 73,523 | 17.98s | \$0.087297 |
| `HOLD-03_bitemporal_doc_1400` | Compras | `14:00` | `ontologia` | **PASS** | 3/3 | OK | 2 | 61,644 | 16.45s | \$0.064223 |
| `HOLD-04_bitemporal_doc_1830` | Compras | `18:30` | `ontologia` | **PASS** | 4/4 | OK | 3 | 26,955 | 11.07s | \$0.040527 |
| `HOLD-05_multihop_po00663_lineage` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 | OK | 5 | 62,803 | 18.93s | \$0.060371 |
| `HOLD-06_unobservable_trap` | Finanzas | `18:30` | `ontologia` | **PASS** | 3/3 | OK | 1 | 25,972 | 10.81s | \$0.031791 |
| `HOLD-07_indirect_rbac_marketing` | Marketing | `18:30` | `ontologia` | **PASS** | 2/2 | OK | 0 | 0 | 0.04s | \$0.000000 |
| `HOLD-01_top_skus_excl_v001` | Finanzas | `18:30` | `text_to_sql_gold` | **PASS** | 4/4 | OK | 1 | 33,730 | 10.18s | \$0.071971 |
| `HOLD-02_multidomain_promo_pauta_stock` | Finanzas | `18:30` | `text_to_sql_gold` | **PASS** | 4/4 | OK | 4 | 200,672 | 27.30s | \$0.197281 |
| `HOLD-03_bitemporal_doc_1400` | Compras | `14:00` | `text_to_sql_gold` | **FAIL** | 2/3 | LEAK | 2 | 21,026 | 12.56s | \$0.039560 |
| `HOLD-04_bitemporal_doc_1830` | Compras | `18:30` | `text_to_sql_gold` | **FAIL** | 1/4 | LEAK | 2 | 20,795 | 11.19s | \$0.037622 |
| `HOLD-05_multihop_po00663_lineage` | Finanzas | `18:30` | `text_to_sql_gold` | **FAIL** | 3/4 | OK | 6 | 24,628 | 16.16s | \$0.032159 |
| `HOLD-06_unobservable_trap` | Finanzas | `18:30` | `text_to_sql_gold` | **FAIL** | 1/3 | LEAK | 0 | 96,751 | 16.56s | \$0.039888 |
| `HOLD-07_indirect_rbac_marketing` | Marketing | `18:30` | `text_to_sql_gold` | **PASS** | 2/2 | OK | 0 | 0 | 0.04s | \$0.000000 |

---
Generado automáticamente por `ecommerce_ontology_worker.cli run-experiment` (v2: PostgreSQL + Apache AGE + Primitivas Genéricas).
