# Experimento Justo v3 · 1 Grafo por Tenant + SCD Tipo 2 (`claude-sonnet-5-5`)

- **Fecha:** 2026-12-14
- **Proveedor / Modelo:** Anthropic Direct · `claude-sonnet-5-5` (Prompt Caching `5m`)
- **Tarifas oficiales registradas en `pricing.py` y Langfuse v4:** Input `\$2.00/1M`, Output `\$10.00/1M`, Cache Write (5m) `\$2.50/1M`, Cache Read `\$0.10/1M` (`0.05x`).
- **Arquitectura evaluada:** Grafo único por empresa en PostgreSQL 16 + Apache AGE 1.5.0 (`tenant_taller_brumaveta`, SCD Tipo 2) + `ontology.evidence_index` deduplicado + 6 primitivas genéricas sin spoilers (`semantic_catalog.json v4.1.0`).
- **Sesión Langfuse v4 (costo nativo verificado `\$0.740365`):**
  - `exp-brumaveta-sonnet-5-5-v3-scd2-holdout` (`14` corridas · Holdout `ontologia` vs. `text_to_sql_gold`)

## Resultados Holdout (7 preguntas · 14 corridas reales)

| Modo | PASS Holdout | Sin fuga temporal | Citas PROV-O | Tokens | Cache Hit % | Costo USD | Costo / consulta | Latencia media |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`ontologia`** (1 Grafo SCD2 + 6 primitivas + `PROV-O`) | **7/7 (100.0%)** | **7/7 (100.0%)** | 12 | 271,754 | 71.7% | **\$0.321886** | **\$0.045984** | 11.87s |
| `text_to_sql_gold` (Gold + Silver, sin grafo ni docs) | 3/7 (42.9%) | 4/7 (57.1%) | 15 | 397,602 | 73.3% | \$0.418481 | \$0.059783 | 13.43s |

- **Costo total real (14 corridas):** **\$0.740367 USD** (vs. \$1.541088 sin caché → ahorro **-\$0.800721 USD / -52.0%**).
- **Comparativa vs. Haiku 5.5 + Ontología:** `ontologia` empató el **7/7 (100.0%)** pero a **17.3×** el costo de Haiku 5.5 + Ontología (`\$0.3219` vs. `\$0.0186`), mientras que `text_to_sql_gold` cayó a **3/7 (42.9%)** (incluyendo fuga temporal real en `HOLD-03` al consultar revisiones posteriores al corte `14:00` y fallos estructurales en `HOLD-04` y `HOLD-05` por ausencia de acceso a correos/PDFs).

## Artefactos

- [exp-sonnet-5-5-v3-scd2-holdout-resumen.md](./exp-sonnet-5-5-v3-scd2-holdout-resumen.md) · [exp-sonnet-5-5-v3-scd2-holdout.json](./exp-sonnet-5-5-v3-scd2-holdout.json)
- [Dashboard gráfico comparativo multi-modelo](../../dashboard-comparativo-modelos-ontologia.html)
