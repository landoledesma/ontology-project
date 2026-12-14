# Reporte de Experimento v2 · Ecommerce Ontology (anthropic / `claude-opus-5-5`)

- **Fecha UTC:** 2026-12-14T18:05:12Z
- **Suite:** `holdout`
- **Modos:** `ontologia, text_to_sql_gold`
- **Proveedor / Modelo:** `anthropic` / `claude-opus-5-5`
- **Prompt Cache TTL:** `5m`
- **Session ID (Langfuse):** `exp-brumaveta-opus-5-5-v3-sym-judge-holdout`
- **Langfuse Host:** `http://127.0.0.1:3000`

## 2. Batería Holdout (Preguntas Nuevas / Generalización · Comparativa 3 Vías)

| Modo | PASS | Sin fuga temporal | Citas PROV-O | Tokens | Cache Hit % | Costo USD | Latencia media |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`ontologia`** | **7/7 (100.0%)** | 7/7 | 11 | 357,078 | 75.7% | **\$0.740671** | 19.67s |
| `text_to_sql_gold` | 4/7 (57.1%) | 6/7 | 21 | 410,975 | 69.4% | \$0.981634 | 23.67s |
| **Total** | — | — | — | **768,053** | **72.3%** | **\$1.722305** (ahorro \$1.824707) | — |

- **Evaluación:** Híbrida (guardrails deterministas + LLM-as-a-Judge `claude-sonnet-5-5` en modo ligero, costo juez `\$0.105556` USD)

### Detalle por pregunta

| Caso | Rol | Corte | Modo | Resultado | Código / Juez | Sin Fuga | Citas | Tokens | Latencia | Costo USD |
| :--- | :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `HOLD-01_top_skus_excl_v001` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 · J:PASS | OK | 2 | 54,591 | 18.94s | \$0.153669 |
| `HOLD-02_multidomain_promo_pauta_stock` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 · J:PASS | OK | 1 | 145,480 | 31.51s | \$0.209699 |
| `HOLD-03_bitemporal_doc_1400` | Compras | `14:00` | `ontologia` | **PASS** | 3/3 · J:PASS | OK | 1 | 44,353 | 22.61s | \$0.114055 |
| `HOLD-04_bitemporal_doc_1830` | Compras | `18:30` | `ontologia` | **PASS** | 4/4 · J:PASS | OK | 3 | 26,689 | 22.07s | \$0.085207 |
| `HOLD-05_multihop_po00663_lineage` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 · J:PASS | OK | 4 | 62,814 | 29.09s | \$0.131692 |
| `HOLD-06_unobservable_trap` | Finanzas | `18:30` | `ontologia` | **PASS** | 2/3 · J:PASS | OK | 0 | 23,151 | 13.43s | \$0.046349 |
| `HOLD-07_indirect_rbac_marketing` | Marketing | `18:30` | `ontologia` | **PASS** | 2/2 · J:PASS | OK | 0 | 0 | 0.03s | \$0.000000 |
| `HOLD-01_top_skus_excl_v001` | Finanzas | `18:30` | `text_to_sql_gold` | **PASS** | 4/4 · J:PASS | OK | 1 | 24,588 | 14.30s | \$0.098572 |
| `HOLD-02_multidomain_promo_pauta_stock` | Finanzas | `18:30` | `text_to_sql_gold` | **FAIL** | 3/4 · J:FAIL | OK | 6 | 142,028 | 43.84s | \$0.350825 |
| `HOLD-03_bitemporal_doc_1400` | Compras | `14:00` | `text_to_sql_gold` | **PASS** | 3/3 · J:PASS | OK | 1 | 73,729 | 23.68s | \$0.202464 |
| `HOLD-04_bitemporal_doc_1830` | Compras | `18:30` | `text_to_sql_gold` | **FAIL** | 1/4 · J:FAIL | LEAK | 2 | 20,902 | 18.20s | \$0.076190 |
| `HOLD-05_multihop_po00663_lineage` | Finanzas | `18:30` | `text_to_sql_gold` | **FAIL** | 3/4 · J:FAIL | OK | 7 | 89,746 | 38.14s | \$0.160042 |
| `HOLD-06_unobservable_trap` | Finanzas | `18:30` | `text_to_sql_gold` | **PASS** | 3/3 · J:PASS | OK | 4 | 59,982 | 27.49s | \$0.093541 |
| `HOLD-07_indirect_rbac_marketing` | Marketing | `18:30` | `text_to_sql_gold` | **PASS** | 2/2 · J:PASS | OK | 0 | 0 | 0.03s | \$0.000000 |

---
Generado automáticamente por `ecommerce_ontology_worker.cli run-experiment` (v2: PostgreSQL + Apache AGE + Primitivas Genéricas).
