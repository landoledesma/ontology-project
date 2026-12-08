# Estado de Implementación · PoC Ecommerce Ontology (Taller Brumaveta)

> **Última actualización:** 2026-12-07  
> **Especificación vigente:** [SPEC.md](./SPEC.md)  
> **Estado general:** `COMPLETADO Y VALIDADO CON LLM REAL (28/28 tests pasando · Claude Haiku 5.5 100% PASS en Ontología · Stack Podman activo en http://127.0.0.1:8000)`

## Resumen de bloques

| Bloque | Descripción | Estado | Gate de verificación | Bitácora de cierre |
| :--- | :--- | :--- | :--- | :--- |
| **Bloque 0** | Prerrequisitos locales (Python, `uv`, dataset, Podman + Compose) | `COMPLETADO` | `verify_dataset.py` + `podman ps` + `podman run` + `podman-compose --version` | [bloque-00-completado.md](./bitacora/bloque-00-completado.md) |
| **Bloque 1** | Infra Podman (`Azurite` + `Postgres`) + Pipeline y Ontología Caso 1 (`V-001`) | `COMPLETADO` | `pytest tests/test_bloque_01_pipeline.py` (6/6 passed) | [bloque-01-completado.md](./bitacora/bloque-01-completado.md) |
| **Bloque 2** | Harness `Pydantic AI` (Foundry/Vertex/Vercel) + `EvaluationGate` + REPL (Caso 1) | `COMPLETADO` | `pytest tests/test_bloque_02_harness.py` (5/5 passed) + CLI A/B | [bloque-02-completado.md](./bitacora/bloque-02-completado.md) |
| **Bloque 3A** | Ampliación Casos 2–5 (Shopify bitemporal, Buen Fin MX, Caja, `PO-00663`) | `COMPLETADO` | `pytest tests/test_bloque_03a_casos.py` (5/5 passed) + Regresión 16/16 | [bloque-03a-completado.md](./bitacora/bloque-03a-completado.md) |
| **Bloque 3B** | Ampliación Casos 6–9 (Meta/Soporte, `V-076`, Auditoría 3PL, CRO móvil) | `COMPLETADO` | `pytest tests/test_bloque_03b_casos.py` (6/6 passed) + `EvaluationGate` completo | [bloque-03b-completado.md](./bitacora/bloque-03b-completado.md) |
| **Bloque 4** | API `FastAPI` + Worker en cola Postgres + Contenedores Podman + Demo Web/SSE | `COMPLETADO` | `podman-compose up -d` + `pytest tests/test_bloque_04_e2e.py` (5/5) + Regresión 27/27 | [bloque-04-completado.md](./bitacora/bloque-04-completado.md) |

---

## Experimentos con LLM real + Langfuse self-hosted

- **Langfuse self-hosted (Podman):** el archivo [compose.langfuse.yaml](../app/compose.langfuse.yaml) ya quedó actualizado a **Langfuse v4** (`ClickHouse 25.12-alpine` + `Redis 7` con `noeviction` + ingesta OTLP v4) para nuevas instalaciones. *(Las corridas históricas de abajo se registraron originalmente el 2026-12-07 sobre Langfuse `v3.227.1` en `http://127.0.0.1:3000`, con **277 trazas** y **895 scores**).*
- **Validación completa ejecutada (`claude-haiku-5-5` vía `LLM_PROVIDER=anthropic`):**
  - **Batería canónica A/B + Q16 (`exp-brumaveta-haiku-5-5-ab-full`):** **`9/9` PASS (100%) en `ontologia`** (\$0.0363 USD) + **`16/16` OK (100%) en `Q01`–`Q16`** (\$0.0645 USD) vs. **`2/9` PASS (22.2%) en `text_to_sql`** (~\$0.0798 USD reales al incluir 4 corridas con explosión >64k tokens).
  - **Batería A/B de preguntas ambiguas estilo fundador sin IDs ni SKUs (`exp-brumaveta-haiku-5-5-ambiguous-ab`):** **`9/9` PASS (100%, 38/38 checks) en `ontologia`** (\$0.0343 USD, 14.7 s prom.) vs. **`0/9` PASS (0%, 6/38 checks) en `text_to_sql`** (\$0.0799 USD, **2.33× más caro**, 27.1 s prom.).
  - **Gasto total de validación (62 corridas incluyendo smoke + E2E HTTP/SSE en Podman):** **~\$0.30 USD** (promedio **\$0.0038–\$0.0040 USD por consulta** en `ontologia`).
  - **Actas y reportes:** [experimento-haiku-5-5-langfuse.md](./bitacora/experimento-haiku-5-5-langfuse.md) · [exp-haiku-5-5-ab-full.json](./bitacora/exp-haiku-5-5-ab-full.json) · [exp-haiku-5-5-ambiguous-ab.json](./bitacora/exp-haiku-5-5-ambiguous-ab.json).
- **Referencia histórica (`gemini-3.5-flash-lite`):** **9/9 PASS en `ontologia`** (sumando `v1`+`v2` por `503`) vs. **1/9 PASS en `text_to_sql`** + **12/16 `Q01`–`Q16` OK** (~2.1× más caro por consulta que Haiku 5.5). Acta: [experimento-llm-langfuse.md](./bitacora/experimento-llm-langfuse.md) · [exp-flash-lite-ab-full.json](./bitacora/exp-flash-lite-ab-full.json).

---

## Nota para corrida con LLM remoto (opcional)

Toda la implementación, las compuertas `pySHACL`, el `EvaluationGate` (8 casos de control + 16 preguntas + 9 evaluaciones ambiguas de fundador), el enrutamiento `ModelFactory` (`anthropic`, `azure_foundry`, `gemini`, `vertex`, `vercel`, `mock`) y el flujo E2E en contenedores Podman pasan 28/28 en modo determinista `LLM_PROVIDER=mock`, y validan 100% en vivo con `LLM_PROVIDER=anthropic` (`claude-haiku-5-5`).

Para evaluar con un modelo remoto real sin modificar código, copiar [app/.env.example](../app/.env.example) a `app/.env` y completar las credenciales del proveedor elegido:
- **Anthropic Direct (activo para pruebas):** `LLM_PROVIDER=anthropic`, `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL=claude-haiku-5-5`
- **Azure AI Foundry (principal producción):** `LLM_PROVIDER=azure_foundry`, `AZURE_FOUNDRY_ENDPOINT`, `AZURE_FOUNDRY_API_KEY`, `AZURE_FOUNDRY_DEPLOYMENT`
- **Google Vertex AI (respaldo 1):** `LLM_PROVIDER=vertex`, `VERTEX_PROJECT_ID`, `VERTEX_LOCATION`, `VERTEX_MODEL`
- **Vercel AI Gateway (respaldo 2):** `LLM_PROVIDER=vercel`, `VERCEL_AI_GATEWAY_API_KEY`, `VERCEL_AI_GATEWAY_MODEL`

---

## Reglas de actualización de este archivo

- Cuando un bloque pase todas sus pruebas, el responsable cambia su estado a `COMPLETADO`, coloca el enlace activo a `bitacora/bloque-XX-completado.md` y marca el siguiente bloque como `LISTO PARA INICIAR`.
- Si un bloque queda a medias o bloqueado por un tema externo (ej. falta de API key o fallo de Podman), se deja en `EN PROGRESO` o `BLOQUEADO` anotando el motivo exacto debajo del resumen.
