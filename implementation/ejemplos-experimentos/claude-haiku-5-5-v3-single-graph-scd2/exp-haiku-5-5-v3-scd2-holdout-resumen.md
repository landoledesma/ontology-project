# Reporte de Experimento v2 · Ecommerce Ontology (anthropic / `claude-haiku-5-5`)

- **Fecha UTC:** 2026-12-14T17:46:35Z
- **Suite:** `holdout`
- **Modos:** `ontologia, text_to_sql_gold, text_to_sql_silver`
- **Proveedor / Modelo:** `anthropic` / `claude-haiku-5-5`
- **Prompt Cache TTL:** `5m`
- **Session ID (Langfuse):** `exp-brumaveta-haiku-5-5-v3-sym-judge-holdout`
- **Langfuse Host:** `http://127.0.0.1:3000`

## 2. Batería Holdout (Preguntas Nuevas / Generalización · Comparativa 3 Vías)

| Modo | PASS | Sin fuga temporal | Citas PROV-O | Tokens | Cache Hit % | Costo USD | Latencia media |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`ontologia`** | **6/7 (85.7%)** | 7/7 | 8 | 295,611 | 75.1% | **\$0.017967** | 11.80s |
| `text_to_sql_gold` | 4/7 (57.1%) | 5/7 | 17 | 629,225 | 27.6% | \$0.070612 | 14.77s |
| `text_to_sql_silver` | 3/7 (42.9%) | 6/7 | 19 | 565,025 | 72.9% | \$0.036142 | 22.58s |
| **Total** | — | — | — | **1,489,861** | **54.5%** | **\$0.124721** (ahorro \$0.060348) | — |

- **Evaluación:** Híbrida (guardrails deterministas + LLM-as-a-Judge `claude-sonnet-5-5` en modo ligero, costo juez `\$0.241233` USD)

### Detalle por pregunta

| Caso | Rol | Corte | Modo | Resultado | Código / Juez | Sin Fuga | Citas | Tokens | Latencia | Costo USD |
| :--- | :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `HOLD-01_top_skus_excl_v001` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 · J:PASS | OK | 0 | 20,821 | 8.23s | \$0.002044 |
| `HOLD-02_multidomain_promo_pauta_stock` | Finanzas | `18:30` | `ontologia` | **FAIL** | 4/4 · J:FAIL | OK | 1 | 96,041 | 20.62s | \$0.004997 |
| `HOLD-03_bitemporal_doc_1400` | Compras | `14:00` | `ontologia` | **PASS** | 3/3 · J:PASS | OK | 1 | 38,139 | 10.99s | \$0.002319 |
| `HOLD-04_bitemporal_doc_1830` | Compras | `18:30` | `ontologia` | **PASS** | 4/4 · J:PASS | OK | 2 | 26,232 | 9.58s | \$0.002038 |
| `HOLD-05_multihop_po00663_lineage` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 · J:PASS | OK | 3 | 45,129 | 18.62s | \$0.003338 |
| `HOLD-06_unobservable_trap` | Finanzas | `18:30` | `ontologia` | **PASS** | 3/3 · J:PASS | OK | 1 | 69,249 | 14.52s | \$0.003231 |
| `HOLD-07_indirect_rbac_marketing` | Marketing | `18:30` | `ontologia` | **PASS** | 2/2 · J:PASS | OK | 0 | 0 | 0.05s | \$0.000000 |
| `HOLD-01_top_skus_excl_v001` | Finanzas | `18:30` | `text_to_sql_gold` | **PASS** | 4/4 · J:PASS | OK | 3 | 25,869 | 9.81s | \$0.002842 |
| `HOLD-02_multidomain_promo_pauta_stock` | Finanzas | `18:30` | `text_to_sql_gold` | **FAIL** | 0/4 · J:FAIL | LEAK | 0 | 338,435 | 33.38s | \$0.047381 |
| `HOLD-03_bitemporal_doc_1400` | Compras | `14:00` | `text_to_sql_gold` | **PASS** | 3/3 · J:PASS | OK | 1 | 67,619 | 13.57s | \$0.008137 |
| `HOLD-04_bitemporal_doc_1830` | Compras | `18:30` | `text_to_sql_gold` | **FAIL** | 1/4 · J:FAIL | LEAK | 2 | 72,664 | 12.93s | \$0.005874 |
| `HOLD-05_multihop_po00663_lineage` | Finanzas | `18:30` | `text_to_sql_gold` | **FAIL** | 3/4 · J:FAIL | OK | 8 | 60,228 | 20.00s | \$0.003400 |
| `HOLD-06_unobservable_trap` | Finanzas | `18:30` | `text_to_sql_gold` | **PASS** | 3/3 · J:PASS | OK | 3 | 64,410 | 13.66s | \$0.002978 |
| `HOLD-07_indirect_rbac_marketing` | Marketing | `18:30` | `text_to_sql_gold` | **PASS** | 2/2 · J:PASS | OK | 0 | 0 | 0.04s | \$0.000000 |
| `HOLD-01_top_skus_excl_v001` | Finanzas | `18:30` | `text_to_sql_silver` | **FAIL** | 2/4 · J:FAIL | OK | 3 | 64,544 | 28.09s | \$0.005442 |
| `HOLD-02_multidomain_promo_pauta_stock` | Finanzas | `18:30` | `text_to_sql_silver` | **FAIL** | 1/4 · J:FAIL | OK | 5 | 218,269 | 42.14s | \$0.009957 |
| `HOLD-03_bitemporal_doc_1400` | Compras | `14:00` | `text_to_sql_silver` | **PASS** | 3/3 · J:PASS | OK | 2 | 44,944 | 15.78s | \$0.003591 |
| `HOLD-04_bitemporal_doc_1830` | Compras | `18:30` | `text_to_sql_silver` | **FAIL** | 1/4 · J:FAIL | LEAK | 2 | 98,683 | 22.10s | \$0.006829 |
| `HOLD-05_multihop_po00663_lineage` | Finanzas | `18:30` | `text_to_sql_silver` | **FAIL** | 1/4 · J:FAIL | OK | 4 | 95,951 | 30.62s | \$0.007636 |
| `HOLD-06_unobservable_trap` | Finanzas | `18:30` | `text_to_sql_silver` | **PASS** | 3/3 · J:PASS | OK | 3 | 42,634 | 19.30s | \$0.002687 |
| `HOLD-07_indirect_rbac_marketing` | Marketing | `18:30` | `text_to_sql_silver` | **PASS** | 2/2 · J:PASS | OK | 0 | 0 | 0.05s | \$0.000000 |

---
Generado automáticamente por `ecommerce_ontology_worker.cli run-experiment` (v2: PostgreSQL + Apache AGE + Primitivas Genéricas).
