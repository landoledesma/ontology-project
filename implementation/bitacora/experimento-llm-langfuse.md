# Bitácora de Experimento Real con LLM + Langfuse Self-Hosted (Taller Brumaveta)

> **Fecha:** 2026-12-07  
> **Stack de observabilidad:** Langfuse v3 self-hosted en Podman (`http://127.0.0.1:3000`) reutilizando `ecommerce-ontology-postgres` (base dedicada `langfuse`) + ClickHouse + Redis + MinIO ([compose.langfuse.yaml](../../app/compose.langfuse.yaml))  
> **Regresión completa (`pytest`):** `27 passed in 213.94s` (100% en verde tras los ajustes detectados por trazas reales)

---

## 1. Infraestructura Langfuse desplegada en Podman

- **Base de datos relacional:** reutiliza el contenedor existente `ecommerce-ontology-postgres` mediante base de datos dedicada `langfuse` (sin contenedores Postgres duplicados ni SQLite).
- **Servicios agregados en [compose.langfuse.yaml](../../app/compose.langfuse.yaml) sobre la red `app_default`:**
  - `ecommerce-ontology-langfuse-clickhouse` (`docker.io/clickhouse/clickhouse-server:24.8-alpine`)
  - `ecommerce-ontology-langfuse-redis` (`docker.io/library/redis:7-alpine`)
  - `ecommerce-ontology-langfuse-minio` (`cgr.dev/chainguard/minio:latest`, bucket `langfuse`)
  - `ecommerce-ontology-langfuse-worker` (`docker.io/langfuse/langfuse-worker:3`)
  - `ecommerce-ontology-langfuse-web` (`docker.io/langfuse/langfuse:3`, puerto `3000`)
- **Acceso local preprovisionado (headless):**
  - URL: `http://127.0.0.1:3000`
  - Usuario: `admin@ecommerce-ontology.local` / `EcomOntologyDev2026!`
  - Llaves locales en `app/.env`: `pk-lf-ecom-ontology-brumaveta-local` / `sk-lf-ecom-ontology-brumaveta-local`
- **Instrumentación implementada:**
  - [observability.py](../../app/packages/core/ecommerce_ontology_core/observability.py): exportación OTLP a `/api/public/otel/v1/traces`, propagación de `langfuse.trace.name`, `langfuse.session.id`, `langfuse.user.id`, `langfuse.trace.tags` a todos los spans hijos y envío automático de scores de evaluación a `/api/public/scores` (`exact_match`, `cut_leak_free`, `eval_pass`, `citations_verified`, `estimated_cost_usd`, `status_ok`).
  - **Evidencia registrada en Langfuse:** `80` trazas y `339` scores en total entre las sesiones `smoke-langfuse-check`, `exp-brumaveta-flash-lite-ab-full` (`v1`, 42 trazas) y `exp-brumaveta-flash-lite-ab-v2` (`v2`, 34 trazas).

---

## 2. Resultados experimentales con LLM real (`gemini-3.5-flash-lite`)

### A. 8 Casos de Control contra `expected.json` (9 evaluaciones · A/B `ontologia` vs. `text_to_sql`)

| Caso | `ontologia` (`gemini-3.5-flash-lite`) | `text_to_sql` *(sin ontología)* | Hallazgo en trazas de Langfuse |
| :--- | :--- | :--- | :--- |
| **Caso 1 · `V-001` corte `14:00`** | **PASS** (`v1` y `v2`): `139` uds / `20.7 d` / `2026-11-27`, 1 cita, `9.3s`, \$0.0079 | **FAIL**: `v1` `BinderException`; `v2` leyó **`137`** de `18:30` (**fuga bitemporal**), `33.6k` tok / \$0.0136 | Sin ontología hay fuga bitemporal y ~2× consumo de tokens. |
| **Caso 1 · `V-001` corte `18:30`** | **PASS** (`v1` y `v2`): `137` uds / `20.4 d` / `2026-12-03`, 3 citas (PDF+correo), `5.7s`, \$0.0063 | **FAIL**: `v2` completó con `29.7k` tok / \$0.0123 pero falló exactitud y evidencia | Exactitud y 3 citas `PROV-O` en 5.7 s. |
| **Caso 2 · Reembolso `81000004668`** (`14:00` vs `18:30`) | **PASS** (`v1` y `v2`): `14:00=0`, `18:30=1` (`152,900` minor), 1 cita, ~12s, \$0.0145 | **FAIL**: `v1` hizo 14 SQLs (`62.3s`, `23.4k` tok) sin hallar el monto exacto | Aislamiento bitemporal exacto. |
| **Caso 3 · Buen Fin MX `2025 vs 2026`** | **PASS** (`v2`; `v1` fue `503`): `2025=$22,971.34`, `2026=$19,214.54`, `12.2s`, \$0.0059 | **FAIL**: `v2` consumió **`71,787` tokens (\$0.0356)** y reventó límite de `64k` sin calcular el puente | **6× más caro** sin ontología y falló por complejidad multi-tabla. |
| **Caso 4 · Caja `BILL-01608` vs Amazon MX** | **PASS** (`v1` y `v2`): `2026-11-25` vs est. `2026-11-27`, 1 cita, `5.7–6.3s`, \$0.0072 | **PASS** (`v1` y `v2`): `17.8k–21.3k` tok, `9.9–21.8s`, \$0.0072–\$0.0088 | Único caso resuelto por `text_to_sql` (más lento y sin `PROV-O` real). |
| **Caso 5 · `PO-00663` dos facturas \$937.20** | **PASS** (`v1`; `v2` fue `503` en `18:30`): `BILL-00712` `93720 → 0` (`n=2`), 2 citas, `10.3s`, \$0.0139 | **FAIL**: `v2` (`18:30`) gastó `38,590` tok (`42.4s`) y falló conciliación `BP-BILL-00712` | Regla anti-deduplicación y conciliación exacta en ambos cortes. |
| **Caso 6 · `META-2026-11` + Fletes + RBAC Soporte** | **PASS** (`v2` tras ajuste RBAC): `META=$3,371.14` (diff 0), 2 fletes `\$7.35`, `Soporte OK` + `Soporte DENIED`, \$0.0082 | **FAIL** (`v1` error SQL; `v2` `429`) | Trazas revelaron bug de herramientas expuestas a `Soporte`; corregido y validado en `v2`. |
| **Caso 7 · Auditoría 3PL-US** | **PASS** (`v1` y `v2`): `64` líneas / `USD 258.60` (`58` sobrepeso ≤167g + `6` cancelados), 1 cita, `5.6s`, \$0.0058 | **FAIL** (`v1` error SQL / `429`; `v2` `429`) | Exacto al centavo en `5.6 s`. |
| **Caso 8 · CRO móvil `SHOP-US` + `V-001 → V-005`** | **PASS** (`v2`; `v1` fue `503`): `3.35%` vs `11.00%`/`8.55%`, `V-005` (`175` pedidos), `6.5k` tok, \$0.0065 | **FAIL** (`v1` error SQL; `v2` `429`) | Rol `Marketing` exacto sin acceso financiero. |

- **Marcador consolidado (`v1` + `v2`):** **`ontologia` 9/9 PASS (100%)** vs. **`text_to_sql` 1/9 PASS (11.1%)**.

### B. 16 Preguntas Abiertas (`Q01`–`Q16` en `v1` · [exp-flash-lite-ab-full.json](./exp-flash-lite-ab-full.json))

- **12/16 `OK`** con datos reales y citas `PROV-O` (`Q03`–`Q10`, `Q12`–`Q15`; costo total \$0.0991 USD, promedio \$0.0083 USD y ~16,360 tokens por consulta).
- **4/16 no completaron en `v1`:**
  - `Q01`: excedió el límite anterior de `32k` tokens (`40,454` tokens tras 19 herramientas de 5 dominios); límite elevado a `64k` tokens / 24 pasos.
  - `Q02`, `Q11`, `Q16`: `HTTP 503 UNAVAILABLE` de Google AI Studio Free Tier (`Q02` y `Q16` sí pasaron exactos en `Caso 3` y `Caso 8` de `v2`).
- **Calidad cualitativa observada:** en preguntas tácticas/cuantitativas con métricas Gold claras (`Q03`–`Q05`, `Q07`, `Q09`, `Q10`, `Q12`–`Q15`) `gemini-3.5-flash-lite` respondió con gran precisión; en preguntas estratégicas más abiertas (`Q06`, `Q08`) conviene evaluar escalamiento a un modelo más fuerte (`gemini-4-hydrogen` con `thinking_level=low` o `Claude Haiku 5.5` / `Terra`).

---

## 3. Cuatro mejoras de producción detectadas gracias a Langfuse

1. **Superficie de herramientas de mínimo privilegio por rol (`agent.py`):** `Soporte` y `Marketing` ya no reciben `query_rdf_graph`, `lookup_evidence` ni `simulate_scenario` (evitando denegaciones innecesarias al intentar consultar grafos financieros).
2. **Presupuesto para síntesis ejecutiva multi-dominio (`policy.py`):** `ExecutionBudget` ampliado de `32k` / `16` pasos a `64k` tokens / `24` pasos.
3. **Recuperación justa de errores SQL en baseline (`tools.py`):** `sql_readonly_query` devuelve `{"status": "sql_error", ...}` ante errores de columna/sintaxis de DuckDB (manteniendo `AccessDeniedError` en tablas no autorizadas) para dar una comparación A/B justa.
4. **Fallo rápido en cuota agotada (`agent.py`):** `_is_transient_llm_error` excluye `ModelQuotaExceededError` / `"exceeded your current quota"` para no reintentar en bucle cuando se agota la cuota diaria del proveedor.

---

## 4. Cómo correr la batería con `gemini-4-hydrogen (low)` cuando habilites facturación / pase el `503`

```powershell
Set-Location ./app
uv run python -m ecommerce_ontology_worker.cli eval --full --provider gemini --model gemini-4-hydrogen --session-id exp-brumaveta-hydrogen-low --out ..\implementation\bitacora\exp-hydrogen-low.json
```

*(Para comparar también baseline `text_to_sql` en los 8 casos, agrega `--ab-all`; para correr solo los 8 casos de control sin `Q01`–`Q16`, agrega `--skip-q16`.)*
