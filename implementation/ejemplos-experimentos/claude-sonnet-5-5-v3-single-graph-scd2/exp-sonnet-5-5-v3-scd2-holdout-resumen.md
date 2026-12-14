# Reporte de Experimento v2 · Ecommerce Ontology (anthropic / `claude-sonnet-5-5`)

- **Fecha UTC:** 2026-12-14T17:58:13Z
- **Suite:** `holdout`
- **Modos:** `ontologia, text_to_sql_gold`
- **Proveedor / Modelo:** `anthropic` / `claude-sonnet-5-5`
- **Prompt Cache TTL:** `5m`
- **Session ID (Langfuse):** `exp-brumaveta-sonnet-5-5-v3-sym-judge-holdout`
- **Langfuse Host:** `http://127.0.0.1:3000`

## 2. Batería Holdout (Preguntas Nuevas / Generalización · Comparativa 3 Vías)

| Modo | PASS | Sin fuga temporal | Citas PROV-O | Tokens | Cache Hit % | Costo USD | Latencia media |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`ontologia`** | **7/7 (100.0%)** | 7/7 | 12 | 374,032 | 76.2% | **\$0.376664** | 14.31s |
| `text_to_sql_gold` | 3/7 (42.9%) | 5/7 | 20 | 493,536 | 78.8% | \$0.447135 | 16.56s |
| **Total** | — | — | — | **867,568** | **77.7%** | **\$0.823799** (ahorro \$1.143697) | — |

- **Evaluación:** Híbrida (guardrails deterministas + LLM-as-a-Judge `claude-sonnet-5-5` en modo ligero, costo juez `\$0.106730` USD)

### Detalle por pregunta

| Caso | Rol | Corte | Modo | Resultado | Código / Juez | Sin Fuga | Citas | Tokens | Latencia | Costo USD |
| :--- | :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `HOLD-01_top_skus_excl_v001` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 · J:PASS | OK | 0 | 53,966 | 13.37s | \$0.049035 |
| `HOLD-02_multidomain_promo_pauta_stock` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 · J:PASS | OK | 1 | 131,877 | 26.23s | \$0.132421 |
| `HOLD-03_bitemporal_doc_1400` | Compras | `14:00` | `ontologia` | **PASS** | 3/3 · J:PASS | OK | 1 | 57,429 | 13.79s | \$0.054436 |
| `HOLD-04_bitemporal_doc_1830` | Compras | `18:30` | `ontologia` | **PASS** | 4/4 · J:PASS | OK | 3 | 27,205 | 12.51s | \$0.041498 |
| `HOLD-05_multihop_po00663_lineage` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 · J:PASS | OK | 6 | 65,646 | 23.42s | \$0.068479 |
| `HOLD-06_unobservable_trap` | Finanzas | `18:30` | `ontologia` | **PASS** | 3/3 · J:PASS | OK | 1 | 37,909 | 10.84s | \$0.030795 |
| `HOLD-07_indirect_rbac_marketing` | Marketing | `18:30` | `ontologia` | **PASS** | 2/2 · J:PASS | OK | 0 | 0 | 0.04s | \$0.000000 |
| `HOLD-01_top_skus_excl_v001` | Finanzas | `18:30` | `text_to_sql_gold` | **PASS** | 4/4 · J:PASS | OK | 1 | 24,981 | 10.60s | \$0.023912 |
| `HOLD-02_multidomain_promo_pauta_stock` | Finanzas | `18:30` | `text_to_sql_gold` | **FAIL** | 3/4 · J:FAIL | OK | 4 | 276,217 | 32.39s | \$0.238712 |
| `HOLD-03_bitemporal_doc_1400` | Compras | `14:00` | `text_to_sql_gold` | **FAIL** | 3/3 · J:FAIL | LEAK | 1 | 21,304 | 12.76s | \$0.036792 |
| `HOLD-04_bitemporal_doc_1830` | Compras | `18:30` | `text_to_sql_gold` | **FAIL** | 1/4 · J:FAIL | LEAK | 2 | 21,702 | 13.08s | \$0.041092 |
| `HOLD-05_multihop_po00663_lineage` | Finanzas | `18:30` | `text_to_sql_gold` | **FAIL** | 3/4 · J:FAIL | OK | 9 | 57,998 | 25.98s | \$0.060501 |
| `HOLD-06_unobservable_trap` | Finanzas | `18:30` | `text_to_sql_gold` | **PASS** | 3/3 · J:PASS | OK | 3 | 91,334 | 21.08s | \$0.046126 |
| `HOLD-07_indirect_rbac_marketing` | Marketing | `18:30` | `text_to_sql_gold` | **PASS** | 2/2 · J:PASS | OK | 0 | 0 | 0.03s | \$0.000000 |

---
Generado automáticamente por `ecommerce_ontology_worker.cli run-experiment` (v2: PostgreSQL + Apache AGE + Primitivas Genéricas).
