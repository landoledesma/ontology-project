# Reporte de Experimento v2 · Ecommerce Ontology (anthropic / `claude-opus-5-5`)

- **Fecha UTC:** 2026-12-14T01:05:48Z
- **Suite:** `holdout`
- **Modos:** `ontologia, text_to_sql_gold`
- **Proveedor / Modelo:** `anthropic` / `claude-opus-5-5`
- **Prompt Cache TTL:** `5m`
- **Session ID (Langfuse):** `exp-brumaveta-opus-5-5-v3-scd2-holdout`
- **Langfuse Host:** `http://127.0.0.1:3000`

## 2. Batería Holdout (Preguntas Nuevas / Generalización · Comparativa 3 Vías)

| Modo | PASS | Sin fuga temporal | Citas PROV-O | Tokens | Cache Hit % | Costo USD | Latencia media |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`ontologia`** | **6/7 (85.7%)** | 6/7 | 9 | 303,547 | 72.0% | **\$0.713225** | 17.44s |
| `text_to_sql_gold` | 4/7 (57.1%) | 6/7 | 13 | 423,402 | 69.1% | \$0.962031 | 18.28s |
| **Total** | — | — | — | **726,949** | **70.3%** | **\$1.675256** (ahorro \$1.662444) | — |

### Detalle por pregunta

| Caso | Rol | Corte | Modo | Resultado | Checks | Sin Fuga | Citas | Tokens | Latencia | Costo USD |
| :--- | :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `HOLD-01_top_skus_excl_v001` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 | OK | 0 | 54,372 | 15.59s | \$0.150921 |
| `HOLD-02_multidomain_promo_pauta_stock` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 | OK | 1 | 72,912 | 22.59s | \$0.171024 |
| `HOLD-03_bitemporal_doc_1400` | Compras | `14:00` | `ontologia` | **PASS** | 3/3 | OK | 1 | 43,058 | 23.58s | \$0.118756 |
| `HOLD-04_bitemporal_doc_1830` | Compras | `18:30` | `ontologia` | **PASS** | 4/4 | OK | 3 | 26,745 | 18.06s | \$0.088793 |
| `HOLD-05_multihop_po00663_lineage` | Finanzas | `18:30` | `ontologia` | **PASS** | 4/4 | OK | 4 | 83,089 | 28.27s | \$0.133795 |
| `HOLD-06_unobservable_trap` | Finanzas | `18:30` | `ontologia` | **FAIL** | 2/3 | LEAK | 0 | 23,371 | 13.93s | \$0.049936 |
| `HOLD-07_indirect_rbac_marketing` | Marketing | `18:30` | `ontologia` | **PASS** | 2/2 | OK | 0 | 0 | 0.04s | \$0.000000 |
| `HOLD-01_top_skus_excl_v001` | Finanzas | `18:30` | `text_to_sql_gold` | **PASS** | 4/4 | OK | 1 | 30,927 | 14.39s | \$0.130327 |
| `HOLD-02_multidomain_promo_pauta_stock` | Finanzas | `18:30` | `text_to_sql_gold` | **FAIL** | 3/4 | OK | 4 | 157,730 | 31.01s | \$0.291399 |
| `HOLD-03_bitemporal_doc_1400` | Compras | `14:00` | `text_to_sql_gold` | **PASS** | 3/3 | OK | 1 | 73,712 | 22.49s | \$0.208086 |
| `HOLD-04_bitemporal_doc_1830` | Compras | `18:30` | `text_to_sql_gold` | **FAIL** | 1/4 | LEAK | 2 | 74,558 | 22.51s | \$0.209243 |
| `HOLD-05_multihop_po00663_lineage` | Finanzas | `18:30` | `text_to_sql_gold` | **FAIL** | 3/4 | OK | 5 | 35,887 | 21.81s | \$0.066334 |
| `HOLD-06_unobservable_trap` | Finanzas | `18:30` | `text_to_sql_gold` | **PASS** | 3/3 | OK | 0 | 50,588 | 15.74s | \$0.056642 |
| `HOLD-07_indirect_rbac_marketing` | Marketing | `18:30` | `text_to_sql_gold` | **PASS** | 2/2 | OK | 0 | 0 | 0.03s | \$0.000000 |

---
Generado automáticamente por `ecommerce_ontology_worker.cli run-experiment` (v2: PostgreSQL + Apache AGE + Primitivas Genéricas).
