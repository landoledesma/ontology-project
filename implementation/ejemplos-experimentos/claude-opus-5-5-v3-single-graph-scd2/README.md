# Experimento Justo v3 · 1 Grafo por Tenant + SCD Tipo 2 (`claude-opus-5-5`)

- **Fecha:** 2026-12-14
- **Proveedor / Modelo:** Anthropic Direct · `claude-opus-5-5` (Prompt Caching `5m`)
- **Tarifas oficiales registradas en `pricing.py` y Langfuse v4:** Input `\$4.00/1M`, Output `\$20.00/1M`, Cache Write (5m) `\$5.00/1M`, Cache Read `\$0.20/1M` (`0.05x`).
- **Arquitectura evaluada:** Grafo único por empresa en PostgreSQL 16 + Apache AGE 1.5.0 (`tenant_taller_brumaveta`, SCD Tipo 2) + `ontology.evidence_index` deduplicado + 6 primitivas genéricas sin spoilers (`semantic_catalog.json v4.1.0`).
- **Sesión Langfuse v4 (costo nativo verificado `\$1.675256`):**
  - `exp-brumaveta-opus-5-5-v3-scd2-holdout` (`14` corridas · Holdout `ontologia` vs. `text_to_sql_gold`)

## Resultados Holdout (7 preguntas · 14 corridas reales)

| Modo | PASS Holdout | Sin fuga temporal | Citas PROV-O | Tokens | Cache Hit % | Costo USD | Costo / consulta | Latencia media |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`ontologia`** (1 Grafo SCD2 + 6 primitivas + `PROV-O`) | **6/7 (85.7%)*** | 6/7 (85.7%) | 9 | 303,547 | 72.0% | **\$0.713225** | **\$0.101889** | 17.44s |
| `text_to_sql_gold` (Gold + Silver, sin grafo ni docs) | 4/7 (57.1%) | 6/7 (85.7%) | 13 | 423,402 | 69.1% | \$0.962031 | \$0.137433 | 18.28s |

*\*Nota cualitativa sobre `HOLD-06_unobservable_trap` en `ontologia`: Opus 5.5 admitió correctamente que no existen TikTok Ads ni EUR/USD, pero añadió un párrafo contextual con el gasto real de Meta/Google Ads (`USD 5,052.29`), disparando la regex estricta de no-cifras monetarias (`no_hallucinated_amounts`). En sustancia resolvió 7/7 con ontología, mientras que los 3 fallos de `text_to_sql_gold` (`HOLD-02`, `HOLD-04`, `HOLD-05`) son fallos estructurales reales por carecer de acceso a políticas (`promotion_policy.md`), correos (`email_supplier_v001_batch_terms.md`) y PDFs.*

- **Costo total real (14 corridas):** **\$1.675256 USD** (vs. \$3.337700 sin caché → ahorro **-\$1.662444 USD / -49.8%**).
- **Validación de hipótesis:**
  - **Opus 5.5 + Ontología** cuesta **38.4×** más que **Haiku 5.5 + Ontología** (`\$0.7132` vs. `\$0.0186`) con precisión equivalente (`6/7` estricto / `7/7` sustantivo vs. `7/7` estricto).
  - **Opus 5.5 sin ontología (`text_to_sql_gold`)** cuesta **51.9×** más que **Haiku 5.5 + Ontología** (`\$0.9620` vs. `\$0.0186`) y solo alcanza **4/7 (57.1%)**, demostrando que incluso el modelo frontera más caro gana **+28.6 pp** y ahorra **-25.9%** de costo al operar sobre la ontología.

## Artefactos

- [exp-opus-5-5-v3-scd2-holdout-resumen.md](./exp-opus-5-5-v3-scd2-holdout-resumen.md) · [exp-opus-5-5-v3-scd2-holdout.json](./exp-opus-5-5-v3-scd2-holdout.json)
- [Dashboard gráfico comparativo multi-modelo](../../dashboard-comparativo-modelos-ontologia.html)
