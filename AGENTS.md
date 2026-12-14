# Guía para Agentes de IA · Ecommerce Ontology PoC

Estas instrucciones aplican a cualquier agente de IA o flujo humano-agente que clone, configure, valide o extienda este repositorio.

> **Ruteo rápido (léelo primero para no hacer trabajo innecesario):**
> - **Si quieres instalar, arrancar el stack, correr el experimento justo (`ontologia` vs. `text_to_sql_gold` vs. `text_to_sql_silver`) con un modelo/proveedor o hacerle preguntas a la ontología:** **NO** leas `SPEC.md` ni las bitácoras históricas. Ve directo a [**`app/README.md`**](./app/README.md), usa `scripts/bootstrap.ps1`, `cli doctor` y `cli run-experiment`.
> - **Si quieres modificar código, corregir bugs o agregar nuevos bloques/métricas:** sigue las reglas de abajo.

---

## Punto de entrada para desarrollo / extensión

Antes de modificar código dentro de `app/`, lee en este orden:

1. [README principal](./README.md) — visión general v3, imágenes de contenedores, proveedores LLM y guía de fork empresarial.
2. [Guía de arranque y verificación del entorno (`app/README.md`)](./app/README.md) — **obligatoria en máquinas nuevas** (`scripts/bootstrap.ps1`, `cli doctor`, `cli run-experiment` y `pytest`).
3. [Especificación técnica (`implementation/SPEC.md`)](./implementation/SPEC.md) y [estado actual (`implementation/ESTADO.md`)](./implementation/ESTADO.md).
4. Las bitácoras históricas en [implementation/bitacora/](./implementation/bitacora/README.md) *(solo como registro de cómo se construyó cada bloque)*.

## Reglas de operación y seguridad

- **Nunca subas secretos a Git:** `app/.env` está ignorado por `.gitignore`. Usa únicamente [app/.env.example](./app/.env.example) como plantilla. Nunca escribas API keys reales en código, pruebas, bitácoras o Markdown.
- **Aislamiento de `expected.json`:** `expected.json` dentro de `demo/dataset/brumaveta-raw.zip` jamás debe subirse a Azurite/Blob (`bronze`, `silver`, `gold`, `evidencia`) ni exponerse al contexto o herramientas del agente. Solo lo leen `app/tests/` y `EvaluationGate`.
- **Confirmación antes de instalar software del sistema:** si faltan Python 3.12+, `uv`, Podman/Docker o WSL 2, informa al usuario qué falta y qué instalador se ejecutará antes de modificar el sistema.
- **Compuerta de regresión:** antes y después de cualquier cambio de código, ejecuta `uv run pytest -v` desde `app/` y verifica que el 100% de las pruebas pase en verde (**48/48** en modo determinista `LLM_PROVIDER=mock`).
- **Modo de pruebas vs. LLM real:**
  - Por defecto (`LLM_PROVIDER=mock`), toda la infraestructura, el pipeline, la API, `/graph` y `pytest` se validan a `$0` USD sin API keys externas.
  - Para replicar los benchmarks con LLM real (**Claude Haiku/Sonnet/Opus 5.5**, `azure_foundry`, `gemini`, `vertex`, `vercel`), pide al usuario que coloque sus credenciales en `app/.env`.

## Decisiones técnicas fijas (v3)

- **Código aislado en `app/`**, 100% Python 3.12+ gestionado con `uv` (`pyproject.toml` + `uv.lock`).
- **Stack técnico:** FastAPI (API + SSE + UI), **Pydantic AI** (harness multi-proveedor configurable por `.env` con **6 primitivas semánticas genéricas**, cero acordeón), DuckDB + `dbt-duckdb` sobre Parquet, **PostgreSQL 16 + Apache AGE 1.5.0 (openCypher)** con **1 grafo único por tenant (`tenant_taller_brumaveta`) + SCD Tipo 2**, índice documental deduplicado `ontology.evidence_index` (GIN FTS + `pg_trgm`), validación transaccional bloqueante (`graph_validator.py` con `ROLLBACK`), Azurite (emulador Azure Blob), procedencia `PROV-O` (sin `rdflib`/`pyshacl` en runtime) y **Langfuse v4** opcional vía OpenTelemetry OTLP.
- **Podman en Windows:** `app/compose.yaml` utiliza la imagen `docker.io/apache/age:release_PG16_1.5.0` y **volúmenes nombrados** (`azuritedata`, `pgdata`) para evitar corrupción de PostgreSQL en bind mounts de Windows. Usa `scripts/bootstrap.ps1` (encapsula `podman build` + `podman-compose up -d --no-build`).
- **Integridad de datos, RBAC y evaluación justa:** mantener bitemporalidad estricta (`effective_at`, `known_at`, `extracted_at`), modo operativo vigente por defecto + auditoría `as_of`, aritmética decimal/entera exacta, RBAC estricto (`Finanzas`, `Compras`, `Marketing`, `Soporte`) y aislamiento hermético en el benchmark justo (`text_to_sql_gold` accede a Gold + catálogo de esquema, pero **no** a los grafos Apache AGE ni a `evidencia/` / `operations_documents`).
