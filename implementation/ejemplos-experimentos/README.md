# Experimentos Justos (Cero Acordeón) · Ecommerce Ontology (Taller Brumaveta)

> **Propósito de esta carpeta:**
> Reúne los resultados limpios de la evaluación justa sin spoilers (`semantic_catalog.json v4.1.0`, **0 cifras/IDs/SKUs filtrados** en el catálogo o prompt, simulador genérico y **PostgreSQL 16 + Apache AGE 1.5.0**) en comparativa de **3 vías** (`ontologia` vs. `text_to_sql_gold` con acceso a la capa semántica Gold sin grafos vs. `text_to_sql_silver`).
>
> *Nota:* Todas las corridas previas de v1 (`claude-haiku-5-5`, `claude-haiku-5-5-cache-v4` y `gemini-3.5-flash-lite`) fueron eliminadas por completo.
>
> Para correr un experimento propio con cualquier proveedor/modelo, ve a [app/README.md](../../app/README.md) y usa `run-experiment`.

---

## Catálogo de corridas

| Carpeta | Arquitectura | Modelo / Proveedor | Stack Langfuse | Resultados clave (sin spoilers · v3 SCD2) |
| :--- | :--- | :--- | :---: | :--- |
| [**claude-haiku-5-5-v3-single-graph-scd2/**](./claude-haiku-5-5-v3-single-graph-scd2/README.md) *(vigente)* | **v3 · 1 Grafo por Tenant (`tenant_taller_brumaveta`) + SCD Tipo 2** + `evidence_index` deduplicado | `claude-haiku-5-5` (Anthropic Direct + Prompt Caching `5m`) | **v4 limpio** (`48` corridas + verificación de costo nativo) | **Holdout (7):** `ontologia` **7/7 (100%, \$0.0186)** · `gold` 6/7 (85.7%, \$0.0281) · `silver` 3/7 (42.9%, \$0.0329). **Total 16q:** `ontologia` **15/16 (93.8%, \$0.0642)** · `gold` 11/16 (68.8%) · `silver` 3/16 (18.8%). |
| [**claude-sonnet-5-5-v3-single-graph-scd2/**](./claude-sonnet-5-5-v3-single-graph-scd2/README.md) *(vigente)* | **v3 · 1 Grafo por Tenant + SCD Tipo 2** | `claude-sonnet-5-5` (Anthropic Direct + Prompt Caching `5m`) | **v4 con costo USD nativo** (`14` corridas, `\$0.7404`) | **Holdout (7):** `ontologia` **7/7 (100%, \$0.3219 · 17.3× Haiku)** · `text_to_sql_gold` 3/7 (42.9%, \$0.4185 · 22.6× Haiku). Lift ontología: **+57.1 pp** y **-23.1% costo**. |
| [**claude-opus-5-5-v3-single-graph-scd2/**](./claude-opus-5-5-v3-single-graph-scd2/README.md) *(vigente)* | **v3 · 1 Grafo por Tenant + SCD Tipo 2** | `claude-opus-5-5` (Anthropic Direct + Prompt Caching `5m`) | **v4 con costo USD nativo** (`14` corridas, `\$1.6753`) | **Holdout (7):** `ontologia` **6/7 (85.7% estricto / 7/7 sustantivo, \$0.7132 · 38.4× Haiku)** · `text_to_sql_gold` 4/7 (57.1%, \$0.9620 · 51.9× Haiku). Lift ontología: **+28.6 pp** y **-25.9% costo**. |
| [**claude-haiku-5-5-v2-age-fair/**](./claude-haiku-5-5-v2-age-fair/README.md) *(histórico v2)* | v2 · 2 grafos por corte (`brumaveta_corte_*`) | `claude-haiku-5-5` (Anthropic Direct + Prompt Caching `5m`) | v4 (`48` corridas) | `ontologia`: 12/16 (75.0% · Holdout 7/7, \$0.0596) · `text_to_sql_gold`: 7/16 (43.8%, \$0.0620) · `text_to_sql_silver`: 2/16 (12.5%, \$0.0710). |

## Reportes visuales en HTML

- **Dashboard gráfico comparativo multi-modelo (Haiku 5.5 vs. Sonnet 5.5 vs. Opus 5.5 · costos, tokens y eficiencia):** [dashboard-comparativo-modelos-ontologia.html](../dashboard-comparativo-modelos-ontologia.html) (regenerable con `uv run python scripts/build_experiment_dashboard.py`).
- **Reporte detallado v3 (Claude Haiku 5.5 · 48 corridas):** [reporte-experimento-v3-scd2-haiku-5-5.html](../reporte-experimento-v3-scd2-haiku-5-5.html) (también servido en `http://127.0.0.1:8000/report`).
