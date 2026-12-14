# Experimento Justo v2 (Cero Acordeón · Catálogo `v4.1.0`) · `claude-haiku-5-5`

- **Fecha UTC:** 2026-12-13
- **Proveedor / Modelo:** `anthropic` / `claude-haiku-5-5` (Prompt Caching `5m`, límite `300,000` tokens/consulta)
- **Motor de grafo:** PostgreSQL 16 + **Apache AGE 1.5.0** (`openCypher`) + `ontology.evidence_index` (FTS + `pg_trgm`)
- **Regla de evaluación («100% formulario, 0% respuestas»):**
  - [semantic_catalog.json](../../../app/services/worker/glossary/semantic_catalog.json) (`v4.1.0`): **0 cifras, 0 SKUs ganadores y 0 IDs de casos** en `terms`, `gold_tables` y `graph_schema` (verificado por prueba automatizada `test_07_zero_spoiler_catalog_generic_simulator_and_graph_search_ranking`).
  - Simulador genérico (`demand_lift_coverage`, `clearance_margin_check`) aplicable a cualquier variante/bodega/ruta, sin costos ni pisos de margen *hardcoded*.
  - `search_nodes` en Apache AGE con ranking genérico por coincidencia de tokens y recencia temporal (`fechaConocimiento` descendente).
- **Observabilidad (Langfuse v4 self-hosted en `http://127.0.0.1:3000`):**
  - Sesión Holdout: `exp-brumaveta-haiku-5-5-v2-zero-spoiler-holdout` (21 corridas)
  - Sesión Ambiguous: `exp-brumaveta-haiku-5-5-v2-zero-spoiler-ambiguous` (27 corridas)

---

## Resumen consolidado (16 preguntas · 48 corridas reales sin spoilers)

| Modo | Ambiguous (9) | Holdout (7) | **Total (16)** | Sin fuga temporal | Tokens | Cache Hit % | Costo USD | USD / consulta | Latencia media |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`ontologia`** *(Apache AGE + 6 primitivas + PROV-O)* | **5/9 (55.6%)** | **7/7 (100.0%)** | **12/16 (75.0%)** | **15/16 (93.8%)** | 951,777 | **74.8%** | **\$0.059632** | **\$0.003727** | 16.21s |
| `text_to_sql_gold` *(Capa semántica Gold sin grafos ni docs)* | 4/9 (44.4%) | 3/7 (42.9%) | **7/16 (43.8%)** | 14/16 (87.5%) | 753,017 | 64.1% | \$0.061952 | \$0.003872 | **16.16s** |
| `text_to_sql_silver` *(Silver crudo)* | 0/9 (0.0%) | 2/7 (28.6%) | **2/16 (12.5%)** | 11/16 (68.8%) | 978,604 | 71.9% | \$0.071032 | \$0.004439 | 23.37s |
| **Total (48 corridas)** | 27 corridas | 21 corridas | **48 corridas** | — | **2,683,398** | **70.7%** | **\$0.192616** | — | — |

- **Ahorro real por Prompt Caching (`5m`):** **-\$0.141970 USD (-42.4%)** (`\$0.192616` real vs. `\$0.334586` sin caché).
- **Progresión limpia por capa arquitectónica (cero spoilers):**
  - Silver crudo → Capa Gold: **`12.5%` → `43.8%`** (**+31.3 pp**).
  - Capa Gold → Ontología v2 (AGE + 6 primitivas + `PROV-O`): **`43.8%` → `75.0%`** (**+31.2 pp**, y **`100.0%` vs. `42.9%` en Holdout**), además de ser **3.7% más barata** que `text_to_sql_gold` (`\$0.0596` vs. `\$0.0620`) y **16.0% más barata** que `text_to_sql_silver` (`\$0.0710`).

---

## Auditoría transparente de fallos (qué reveló quitar el acordeón)

### A. Los 4 fallos estrictos de `ontologia` en `Ambiguous` (0 en `Holdout` · `7/7` PASS)
1. **`AMB-05_caja_vencimientos` (`3/4` — falso negativo de formato en el evaluador):** El modelo respondió **correctamente** (`Checking USD 1,776,679.73`, `BILL-01608 USD 1,824.00` vence `25-nov`, estimación `Amazon MX USD 14,640.80` con `is_estimate=true` el `27-nov`), pero el *scorer* buscaba `"27 nov"` con espacio y el modelo escribió `"27-nov"` con guion.
2. **`AMB-03_riesgo_agotamiento` corte `14:00` (`4/5` — omisión del conteo unitario en el resumen):** Identificó `V-001` con cobertura exacta `20.7 d`, `ETA 2026-11-27`, `0` fugas temporales y cita `PROV-O`, pero en su resumen omitió escribir la cifra literal `139` unidades vendibles.
3. **`AMB-08_inventario_parado` (`3/4` — honestidad anti-alucinación + hallazgo real de ergonomía):** Identificó `V-076` (`522` uds, `USD 9,829.26`), buscó y leyó `promotion_policy.md` y extrajo el piso **`24%`** sin ninguna pista en el prompt. Al ver que Gold no tiene columna `list_price`, devolvió `status="pending"` negándose a inventar el precio de lista para `simulate_scenario` (hallazgo accionable: documentar en la firma de la primitiva que `list_price_usd` se resuelve dinámicamente desde órdenes históricas si se omite).
4. **`AMB-02_pauta_ventas` (`3/4` — decisión de agrupación):** Reportó correctamente el gasto total por canal (`Meta USD 3,371.14` vs `Google USD 1,681.15`), venta atribuida total (`USD 57,050.87`), peor campaña (`BF-MX 2026`, ROAS `1.86`) y conciliación exacta `BILL-01557`, pero no imprimió el subtotal de ventas atribuido separado por plataforma (`Google` vs `Meta`).

### B. Fallos estructurales de `text_to_sql_gold` sin spoilers (`7/16` · `43.8%`)
- **Holdout (`3/7`):** Empató en `HOLD-01` (SQL tabular puro), `HOLD-05` y `HOLD-07` (RBAC), pero falló en **`HOLD-02`** (sin documentos no pudo obtener el piso del `24%` de política comercial), **`HOLD-03`** (**LEAK temporal** al mezclar cortes por falta de aislamiento automático), **`HOLD-04`** (sin acceso al correo bitemporal del proveedor con MOQ `150` / `+4%`) y **`HOLD-06`** (error de acceso al buscar tablas de TikTok/EUR inexistentes).
- **Ambiguous (`4/9`):** Pasó en `AMB-04`, `AMB-05`, `AMB-06` y `AMB-07`, y falló en `AMB-01`, `AMB-02`, `AMB-03` (`14:00` y `18:30`) y `AMB-08` (sin política comercial ni simulador).

---

## Artefactos crudos y reportes de esta corrida

- **Holdout (21 corridas):** [exp-haiku-5-5-v2-holdout-resumen.md](./exp-haiku-5-5-v2-holdout-resumen.md) · [exp-haiku-5-5-v2-holdout.json](./exp-haiku-5-5-v2-holdout.json)
- **Ambiguous (27 corridas):** [exp-haiku-5-5-v2-ambiguous-resumen.md](./exp-haiku-5-5-v2-ambiguous-resumen.md) · [exp-haiku-5-5-v2-ambiguous.json](./exp-haiku-5-5-v2-ambiguous.json)
- **Reporte visual HTML:** [reporte-experimento-v2-haiku-5-5.html](../../reporte-experimento-v2-haiku-5-5.html) *(también servido en `http://127.0.0.1:8000/report`)*
