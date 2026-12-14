# Experimento Justo v3 · 1 Grafo por Tenant + SCD Tipo 2 (`claude-haiku-5-5`)

- **Fecha:** 2026-12-13
- **Proveedor / Modelo:** Anthropic Direct · `claude-haiku-5-5` (Prompt Caching `5m`)
- **Arquitectura evaluada:** Grafo único por empresa en PostgreSQL 16 + Apache AGE 1.5.0 (`tenant_taller_brumaveta`) con versionado **SCD Tipo 2** (`valid_from`, `valid_to`, `known_at`, `is_current`), `ontology.evidence_index` deduplicado, 6 primitivas genéricas sin spoilers (`semantic_catalog.json v4.1.0`) y `observed_unit_price_usd_cents` en `gold_stock_envejecido_cuts`.
- **Sesiones Langfuse v4 (limpio):**
  - `exp-brumaveta-haiku-5-5-v3-scd2-holdout` (`21` corridas)
  - `exp-brumaveta-haiku-5-5-v3-scd2-ambiguous` (`27` corridas)

## Resultados consolidados (16 preguntas · 48 corridas reales)

| Modo | PASS Total | Holdout (7) | Ambiguous (9) | Sin fuga temporal | Tokens | Cache Hit % | Costo USD | Costo / consulta | Latencia media |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`ontologia`** (1 Grafo SCD2 + 6 primitivas + `PROV-O`) | **15/16 (93.8%)** | **7/7 (100.0%)** | **8/9 (88.9%)** | **16/16 (100.0%)** | 957,245 | 72.7% | **\$0.064168** | **\$0.004011** | 17.21s |
| `text_to_sql_gold` (Gold + Silver, sin grafo ni docs) | 11/16 (68.8%) | 6/7 (85.7%) | 5/9 (55.6%) | 15/16 (93.8%) | 867,545 | 63.7% | \$0.068080 | \$0.004255 | 16.30s |
| `text_to_sql_silver` (Silver crudo) | 3/16 (18.8%) | 3/7 (42.9%) | 0/9 (0.0%) | 14/16 (87.5%) | 915,318 | 69.0% | \$0.074829 | \$0.004677 | 24.58s |

- **Costo total real (48 corridas):** **\$0.207077 USD** (vs. \$0.345140 sin caché → ahorro **-\$0.138063 USD / -40.0%**).
- **Resolución de `AMB-08`:** `ontologia` aprobó `4/4` leyendo `observed_unit_price_usd_cents` en Gold + piso `24%` en `promotion_policy.md` y corriendo `simulate_scenario` (`is_projection=true`).
- **Único fallo estricto de `ontologia`:** en `AMB-03 14:00` (`4/5`), entregó cobertura exacta (`20.7 días`), ETA exacta (`2026-11-27`) y 0 fugas temporales sobre el mismo grafo único que contiene `18:30`, omitiendo solo mencionar el entero `139` en el texto del resumen.

## Artefactos en esta carpeta

- [exp-haiku-5-5-v3-scd2-holdout-resumen.md](./exp-haiku-5-5-v3-scd2-holdout-resumen.md) · [exp-haiku-5-5-v3-scd2-holdout.json](./exp-haiku-5-5-v3-scd2-holdout.json)
- [exp-haiku-5-5-v3-scd2-ambiguous-resumen.md](./exp-haiku-5-5-v3-scd2-ambiguous-resumen.md) · [exp-haiku-5-5-v3-scd2-ambiguous.json](./exp-haiku-5-5-v3-scd2-ambiguous.json)
- [Reporte visual HTML consolidado](../../reporte-experimento-v3-scd2-haiku-5-5.html) (también servido en `http://127.0.0.1:8000/report`).
