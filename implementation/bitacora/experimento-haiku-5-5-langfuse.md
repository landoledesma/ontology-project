# Bitácora de Validación Completa con Claude Haiku 5.5 + Preguntas Ambiguas (Taller Brumaveta)

> **Fecha:** 2026-12-07  
> **Modelo evaluado:** `claude-haiku-5-5` vía API directa de Anthropic (`provider=anthropic`, tarifa de lista **\$0.10 / 1M tokens input** y **\$0.50 / 1M tokens output**)  
> **Stack de observabilidad:** Langfuse v3 self-hosted en Podman (`http://127.0.0.1:3000`) — **277 trazas** y **895 scores** acumulados entre Gemini 3.5 Flash Lite y Claude Haiku 5.5  
> **Regresión completa (`pytest`):** **`28 passed in 204.47s`** (100% en verde, incluyendo prueba E2E HTTP/SSE en vivo con `claude-haiku-5-5` y verificación de cero secretos hardcodeados)  
> **Gasto total estimado de toda la validación (62 ejecuciones reales):** **~\$0.30 USD** (6% del presupuesto de \$5.00 USD)

---

## 1. Resumen Ejecutivo · ¿Qué demostró el experimento?

La hipótesis inicial era probar si un modelo mucho más capaz y barato como **Claude Haiku 5.5** reduciría la brecha entre operar **con ontología (Ecommerce Ontology · Company Brain)** y operar **sin ontología (`text_to_sql` directo sobre tablas Silver)**, evaluando además **preguntas ambiguas estilo fundador** (sin SKUs, sin folios de PO ni nombres de tablas).

### Marcador consolidado (Haiku 5.5 vs. Gemini 3.5 Flash Lite)

| Batería / Modo | `gemini-3.5-flash-lite` | `claude-haiku-5-5` | Hallazgo clave |
| :--- | :---: | :---: | :--- |
| **8 Casos de Control · `ontologia`** | `6/9` en `v1` (`9/9` sumando `v1+v2` tras `503`) | **`9/9` PASS (100%) en una sola corrida** | Cero errores, cero fugas bitemporales, **\$0.0363 USD total** (\$0.0040/caso). |
| **8 Casos de Control · `text_to_sql`** | `1/9` PASS (`11.1%`) | **`2/9` PASS (`22.2%`)** | Haiku 5.5 sí mejora a Gemini 3.5 en SQL libre, pero **falla 77.8%** (4 explosiones de tokens >64k, 1 fuga bitemporal, 1 CTE bloqueada, 1 agregación/RBAC). |
| **16 Preguntas de Negocio (`Q01`–`Q16`) · `ontologia`** | `12/16` OK (`4` fallos por `503`/límite 32k) | **`16/16` OK (`100%`)** | **\$0.0645 USD total** (\$0.0040/pregunta); además Haiku 5.5 **no alucinó** cuando faltaba una vista Gold (`Q01`, `Q03`, `Q06`). |
| **Preguntas Ambiguas de Fundador (`AMB-01`–`AMB-08`, 9 evals) · `ontologia`** | — | **`9/9` PASS (`100%`, `38/38` checks)** | **\$0.0343 USD total** (\$0.0038/pregunta), **14.7 s** promedio, 0 fugas bitemporales. |
| **Preguntas Ambiguas de Fundador (`AMB-01`–`AMB-08`, 9 evals) · `text_to_sql`** | — | **`0/9` PASS (`0.0%`, `6/38` checks)** | **\$0.0799 USD total** (**2.33× más caro**), **27.1 s** (**1.85× más lento**). Al volverse ambiguas las preguntas, `text_to_sql` colapsa por completo. |

> **Conclusión central para Ecommerce Ontology:** Un modelo más inteligente y barato como **Claude Haiku 5.5** **NO reemplaza la capa ontológica/semántica** — la **multiplica**. Sin ontología, cuanto más realista y ambigua es la pregunta del fundador (*"¿cómo le fue a mi negocio?"*, *"¿qué pauta nos vendió más?"*, *"¿qué productos se van a agotar?"*), más colapsa `text_to_sql` (**0/9 PASS** y **2.33× más caro** en tokens). Con ontología, Haiku 5.5 logra **100% de exactitud (34/34 ejecuciones: 9/9 control + 16/16 demo + 9/9 ambiguas)** a menos de **0.4 centavos de dólar por consulta**.

---

## 2. Experimento A · Batería Canónica Completa (`exp-brumaveta-haiku-5-5-ab-full`)

- **Archivo crudo:** [exp-haiku-5-5-ab-full.json](./exp-haiku-5-5-ab-full.json)  
- **Sesión Langfuse:** `exp-brumaveta-haiku-5-5-ab-full` (`42` trazas, `0` rate limits, `0` errores HTTP `503`)

### 2.1 Comparativa A/B en los 8 Casos de Control (9 evaluaciones contra `expected.json`)

| Caso | `ontologia` (`claude-haiku-5-5`) | `text_to_sql` *(sin ontología)* | Diagnóstico de trazas en Langfuse |
| :--- | :--- | :--- | :--- |
| **Caso 1 · `V-001` corte `14:00`** | **PASS**: `139` uds / `20.7d` / `2026-11-27`, 1 cita, `9.4s`, `20.1k` tok, **\$0.00271** | **FAIL**: Excedió límite `64k` (**`87,944` tok** / ~\$0.0123), 10 SQLs, `35.2s` | Sin ontología explota el contexto buscando inventario + despachos + POs (**4.4× más tokens**). |
| **Caso 1 · `V-001` corte `18:30`** | **PASS**: `137` uds / `20.4d` / `2026-12-03`, 3 citas (PDF+correo), `13.8s`, `23.7k` tok, **\$0.00361** | **FAIL**: Excedió límite `64k` (**`85,892` tok** / ~\$0.0120), 8 SQLs, `22.2s` | `ontologia` resuelve exacto con PDF/correo `PROV-O` en 13.8s. |
| **Caso 2 · Reembolso `81000004668`** (`14:00` vs `18:30`) | **PASS**: `14:00=0`, `18:30=1` (`152,900` minor), 1 cita, `17.3s`, `34.9k` tok, **\$0.00478** | **PASS**: `14:00` sin fuga + `18:30` exacto, `29.4s`, `45.5k` tok, **\$0.00682** | Haiku 5.5 resolvió el corte bitemporal en SQL (Gemini 3.5 falló), pero **1.7× más lento y 1.43× más caro**. |
| **Caso 3 · Buen Fin MX `2025 vs 2026`** | **PASS**: `2025=\$22,971.34`, `2026=\$19,214.54`, 3 citas, `17.4s`, `26.8k` tok, **\$0.00424** | **FAIL**: CTE `WITH` rechazada por validador `SELECT`-only (`12.8s`) *(habilitada después para Experimento B)* | En el Experimento B (con `WITH` ya habilitado), volvió a explotar en `77,715` tok por complejidad multi-tabla. |
| **Caso 4 · Caja `BILL-01608` vs Amazon MX** | **PASS**: `2026-11-25` vs est. `2026-11-27`, `9.9s`, `22.0k` tok, **\$0.00289** | **PASS**: Exacto (`15.0s`, `18.9k` tok, **\$0.00305**) | Caso más sencillo; ambos aciertan (`ontologia` es 1.5× más rápido y más barato). |
| **Caso 5 · `PO-00663` dos facturas \$937.20** (`14:00` vs `18:30`) | **PASS**: `BILL-00712` `93720 → 0` (`n=2`), 2 citas, `21.9s`, `47.4k` tok, **\$0.00657** | **FAIL**: **`101,719` tok (\$0.01375)**, `44.9s` y **fuga bitemporal en `14:00`** (`BP-BILL-00712` filtrado) | Sin grafo RDF, Haiku afirmó que *"no hay clave explícita con PO-00663"*, costó **2.1× más** y fugó el pago al corte 14:00. |
| **Caso 6 · `META-2026-11` + Fletes + RBAC Soporte** | **PASS**: `META=\$3,371.14`, 2 fletes `\$7.35`, `Soporte OK/DENIED`, 3 citas, `33.4s`, `41.6k` tok, **\$0.00601** | **FAIL**: Finanzas excedió `64k` (**`65,026` tok**); Soporte OK consumió `49.5k` tok (`5.7×` más que `ontologia`) | En lente Soporte, `ontologia` usó `8,623` tok (\$0.0014) vs `text_to_sql` `49,450` tok (\$0.0067). |
| **Caso 7 · Auditoría 3PL-US** | **PASS**: `64` líneas / `USD 258.60` (`58` sobrepeso ≤167g + `6` cancelados), 1 cita, `13.5s`, `25.7k` tok, **\$0.00362** | **FAIL**: Excedió límite `64k` (**`81,486` tok** / ~\$0.0114), 10 SQLs, `17.0s` | Cruzar facturas, pesos del catálogo, estado de pedidos y tarifario sin vista Gold desborda el contexto. |
| **Caso 8 · CRO móvil `SHOP-US` + `V-001 → V-005`** | **PASS**: `P-01` móvil `3.35%` vs `11.00%`/`8.55%`, `V-005` (`175` pedidos), `10.0s`, `10.5k` tok, **\$0.00193** | **FAIL**: `28.8k` tok (\$0.00464); solo midió `V-001` (`7,081` vistas) en vez de `P-01` (`19,324`) y sin acceso RBAC a canastas | `ontologia` entrega afinidad gobernada a Marketing sin exponer tablas financieras ni PII (**2.4× más barato**). |

> **Nota contable de costo en Experimento A:** El reporte JSON suma **\$0.036348 USD** (`252,740` tok) para los 9 casos en `ontologia` y **\$0.034957 USD** (`244,426` tok) para los 5 casos de `text_to_sql` que no excedieron presupuesto; al incluir los **320,348 tokens** realmente consumidos por los 4 casos de `text_to_sql` que reventaron el límite `64k` (~\$0.0448 USD adicionales), el costo real del baseline `text_to_sql` asciende a **~\$0.0798 USD** (**2.2× más caro** que `ontologia`) con solo **2/9 PASS**. *(Tras detectar esto, `agent.py` fue ajustado para contabilizar también los tokens consumidos cuando salta `UsageLimitExceeded`.)*

### 2.2 Las 16 Preguntas Abiertas (`Q01`–`Q16` en `ontologia`)

- **Resultado:** **`16/16` OK (`100%`)**, `415,049` tokens totales, **\$0.064466 USD** (promedio **\$0.00403 USD** y **25,941 tokens** por pregunta; latencia media **16.7 s**).
- **Superioridad cualitativa frente a Gemini 3.5 Flash Lite:**
  - `Q01` completó en `28.8 s` (\$0.00665) con 4 citas verificadas (Gemini 3.5 había fallado).
  - En `Q01`, `Q03` y `Q06`, **Haiku 5.5 demostró cero alucinación**: advirtió explícitamente que las herramientas vigentes aún no exponían una foto diaria/ayer, un ranking de ventas por SKU ni un desglose de campañas Meta/Google con atribución — exactamente el hallazgo que llevó a construir las 3 vistas Gold ejecutivas para el Experimento B.

---

## 3. Evolución de la Capa Semántica para Preguntas Ambiguas de Fundador

Para validar de forma justa preguntas naturales sin IDs ni SKUs (*"¿cómo le fue a mi negocio?"*, *"¿qué pauta nos vendió más?"*, *"¿qué productos corren riesgo de agotarse?"*), se incorporaron **en ambos lados** (Silver para `text_to_sql` y Gold/EvoOntology para `ontologia`):

1. **Silver (accesible al baseline `text_to_sql` + `WITH` CTEs habilitados):**
   - `shopify_orders.parquet` enriquecido con `utm_source` y `utm_campaign` desde `customerJourneySummary.lastVisit.utmParameters` (`36,273` registros).
   - Nuevas tablas Silver `operations_targets.parquet` (`150` metas mensuales por país y rol dueño) y `operations_campaign_product_mapping.parquet` (`244` mapeos campaña-producto).
2. **Gold dbt (`PASS=27 WARN=0 ERROR=0` en `3.39 s`) + Glosario EvoOntology:**
   - `desempeno_pauta_canales` (`gold_desempeno_pauta_cuts`): Meta Ads vs. Google Ads por campaña (gasto diario al FX del evento, clics, pedidos y ventas Shopify atribuidos por UTM, ROAS Nov vs. Oct y cobertura explícita de atribución **46.31%** `571/1,233` pedidos Shopify; advirtiendo que Amazon no trae UTM).
   - `resumen_ejecutivo_negocio` (`gold_resumen_ejecutivo_cuts` + `gold_top_variantes_mtd_cuts` + `operations_targets`): MTD Nov 2026 (**1,917 pedidos pagados / USD 183,265.84**; `US \$97,771` = 68.3% de meta vs `MX \$85,495` = 108.9% de meta), ayer (`22 nov`) vs. promedio 7d y Top SKUs (`V-001` líder con `248` uds).
   - `riesgo_inventario_catalogo`: ranking bitemporal de menor cobertura FBA-US (`V-001`, `V-023`, `V-025`), POs abiertas activas, promociones expuestas y top 5 envejecidos (`V-076` #1).

---

## 4. Experimento B · Preguntas Ambiguas Estilo Fundador (`exp-brumaveta-haiku-5-5-ambiguous-ab`)

- **Archivo crudo:** [exp-haiku-5-5-ambiguous-ab.json](./exp-haiku-5-5-ambiguous-ab.json)  
- **Sesión Langfuse:** `exp-brumaveta-haiku-5-5-ambiguous-ab` (`18` trazas: `9` en `ontologia` vs. `9` en `text_to_sql`, cero SKUs/POs/facturas en los prompts)

| ID | Pregunta natural (sin IDs ni SKUs) | `ontologia` (`claude-haiku-5-5`) | `text_to_sql` *(sin ontología, con CTEs y Silver completo)* |
| :--- | :--- | :--- | :--- |
| **AMB-01** (`Finanzas`, `18:30`) | *¿Cómo le fue a mi negocio este mes y qué requiere mi atención hoy?* | **PASS (`4/4`)**: `1,917` pedidos / `USD 183,265.84` (`82.7%` meta; MX `108.9%`, US `68.3%`) + alertas, `16.4s`, **\$0.00464** | **FAIL (`1/4`)**: Solo leyó Shopify (`1,291` pedidos / `\$127k`), **omitió todo Amazon** y no revisó metas, `21.6s`, **\$0.00515** |
| **AMB-02** (`Marketing`, `18:30`) | *¿Qué pauta nos vendió más en noviembre y dónde estamos desperdiciando dinero en anuncios?* | **PASS (`4/4`)**: Google (`\$29,115.54`, `17.32×` ROAS) > Meta (`\$27,935.33`, `8.29×`), peor `MX \| BF-MX 2026` (`1.86×`), advierte cobertura UTM `46.31%`, `16.0s`, **\$0.00298** | **FAIL (`0/4`)**: Explotó presupuesto `64k` (**`85,741` tok**, `36.5s`, **\$0.01200** — **4× más caro**) |
| **AMB-03** (`Compras`, `14:00`) | *¿Qué productos corren riesgo de agotarse pronto antes de que llegue mercancía?* | **PASS (`5/5`)**: `V-001` en `FBA-US` (`139` uds / `20.7d` / ETA `2026-11-27`), **0 fugas**, `12.9s`, **\$0.00455** | **FAIL (`2/5`)**: Miró `3PL-US` (`66` uds, ~10d), **inventó ETA `2026-12-16` y fugó fecha `2026-12-03`**, `20.5s`, **\$0.00634** |
| **AMB-03** (`Compras`, `18:30`) | *¿Qué productos corren riesgo de agotarse pronto antes de que llegue mercancía y cambió algo hoy?* | **PASS (`5/5`)**: `V-001` (`137` uds / `20.4d` / ETA `2026-12-03`), 3 citas `PROV-O`, `20.1s`, **\$0.00568** | **FAIL (`0/5`)**: Explotó presupuesto `64k` (**`69,591` tok**, `27.8s`, **\$0.00974**) |
| **AMB-04** (`Finanzas`, `18:30`) | *¿Por qué nos quedó menos dinero en México si vendimos más?* | **PASS (`4/4`)**: `\$22,971.34 → \$19,214.54` (`-16.4%`) + recargo `\$1,824` aparte, 4 citas, `19.5s`, **\$0.00460** | **FAIL (`0/4`)**: Explotó presupuesto `64k` (**`77,715` tok**, `35.7s`, **\$0.01088** — **2.4× más caro**) |
| **AMB-05** (`Finanzas`, `18:30`) | *¿Nos alcanza el dinero en caja para pagar lo que vence esta semana o dependemos de Amazon?* | **PASS (`4/4`)**: Checking `\$1,776,679.73` cubre vencimientos `25 nov` (`BILL-01608` `\$1,824`); Amazon MX `27 nov` es estimado, `10.5s`, **\$0.00324** | **FAIL (`0/4`)**: Explotó presupuesto `64k` (**`86,896` tok**, `17.6s`, **\$0.01217** — **3.8× más caro**) |
| **AMB-06** (`Finanzas`, `14:00`) | *¿Nos están cobrando de más en la bodega de Estados Unidos?* | **PASS (`4/4`)**: `64` líneas / `USD 258.60` (`58` sobrepeso ≤167g + `6` cancelados), `11.1s`, **\$0.00362** | **FAIL (`0/4`)**: Explotó presupuesto `64k` (**`73,435` tok**, `32.8s`, **\$0.01028** — **2.8× más caro**) |
| **AMB-07** (`Marketing`, `14:00`) | *¿Por qué casi no vendemos en celular y qué producto extra podríamos ofrecer después de la compra?* | **PASS (`4/4`)**: `P-01` móvil `3.35%` vs `11.00%` desktop / `8.55%` pares + `V-005` (`175` pedidos, sujeto a A/B), `10.7s`, **\$0.00204** | **FAIL (`1/4`)**: Promedió todo el catálogo (`5.60%` en vez de aislar `P-01`) y sin datos de cross-sell inventó upsell de reseñas, `20.2s`, **\$0.00489** |
| **AMB-08** (`Finanzas`, `18:30`) | *¿Tenemos inventario parado que podamos liquidar con descuento sin perder margen?* | **PASS (`4/4`)**: `V-076` `522` uds (`\$9,829.26`, 3PL+FBA) + proyección cumpliendo piso `24%`, `14.8s`, **\$0.00292** | **FAIL (`2/4`)**: Solo vio `3PL-US` (`284` uds / `\$5,347.72`, **omitió `238` uds en `FBA-US`**) y desconoció piso `24%`, `30.8s`, **\$0.00842** (**2.9× más caro**) |

- **Totales Experimento B:**
  - **`ontologia`:** **`9/9` PASS (`100%`)**, `232,965` tokens, **\$0.034278 USD** (**\$0.00381/pregunta**), latencia promedio **14.7 s**.
  - **`text_to_sql`:** **`0/9` PASS (`0%`)**, `567,579` tokens, **\$0.079877 USD** (**\$0.00888/pregunta**), latencia promedio **27.1 s**.

---

## 5. Economía Unitaria y Proyección a Escala con Claude Haiku 5.5

| Escenario de uso mensual (modo `ontologia`) | Consultas / mes | Costo mensual estimado sin prompt caching | Costo mensual estimado con prompt caching (~70% hit) |
| :--- | :---: | :---: | :---: |
| **1 tienda piloto (equipo chico: 15 preguntas/día)** | `450` | **~\$1.75 USD / mes** | **~\$0.95 USD / mes** |
| **1 marca activa (50 preguntas/día)** | `1,500` | **~\$5.85 USD / mes** | **~\$3.15 USD / mes** |
| **10 marcas activas (500 preguntas/día)** | `15,000` | **~\$58.50 USD / mes** | **~\$31.50 USD / mes** |

- **Comparativa de costo por consulta resuelta correctamente (`ontologia`):**
  - `gemini-3.5-flash-lite`: **\$0.0083 USD** promedio (`Q01`–`Q16`, con fallos de disponibilidad `503`).
  - `claude-haiku-5-5`: **\$0.0038 – \$0.0040 USD** promedio (**2.1× más barato que Gemini 3.5 Flash Lite**, sin fallos de cuota/disponibilidad y con calidad de razonamiento superior).

---

## 6. Comandos reproducibles y demo en vivo

- **UI Web en vivo (Podman):** `http://127.0.0.1:8000` → seleccionar proveedor **`anthropic (Anthropic Direct · Claude Haiku 5.5)`** (probado E2E vía `POST /api/queries` + SSE `job-0505207746ad`: `completed`, `24,724` tok, `18.8 s`).
- **Trazas y scores en Langfuse:** `http://127.0.0.1:3000` (sesiones `exp-brumaveta-haiku-5-5-ab-full` y `exp-brumaveta-haiku-5-5-ambiguous-ab`).
- **Re-ejecutar batería canónica o ambigua (con Anthropic o futuro Azure Foundry):**

```powershell
Set-Location ./app
# Batería canónica completa A/B + Q16:
uv run python -m ecommerce_ontology_worker.cli eval --full --ab-all --provider anthropic --model claude-haiku-5-5 --out ..\implementation\bitacora\exp-haiku-5-5-ab-full.json
# Batería A/B de preguntas ambiguas estilo fundador:
uv run python -m ecommerce_ontology_worker.cli eval --ambiguous --provider anthropic --model claude-haiku-5-5 --out ..\implementation\bitacora\exp-haiku-5-5-ambiguous-ab.json
```
