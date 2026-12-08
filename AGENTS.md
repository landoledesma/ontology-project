# Guía para Agentes de IA · Ecommerce Ontology PoC

Estas instrucciones aplican a cualquier agente de IA o flujo humano-agente que clone, configure, valide o extienda este repositorio.

## Punto de entrada obligatorio

Antes de ejecutar comandos, editar código o replicar experimentos, lee en este orden:

1. [README principal](./README.md) — visión general, imágenes de contenedores, proveedores LLM y guía de fork empresarial.
2. [Guía de arranque y verificación del entorno (`app/README.md`)](./app/README.md) — **obligatoria en máquinas nuevas** (Fases 1 a 6: chequeo de Python 3.12+, `uv`, Podman/Docker, Compose, Langfuse v4 opcional, pipeline y `pytest`).
3. [Especificación técnica (`implementation/SPEC.md`)](./implementation/SPEC.md) y [estado actual (`implementation/ESTADO.md`)](./implementation/ESTADO.md).

## Reglas de operación y seguridad

- **Nunca subas secretos a Git:** `app/.env` está ignorado por `.gitignore`. Usa únicamente [app/.env.example](./app/.env.example) como plantilla. Nunca escribas API keys reales en código, pruebas, bitácoras o Markdown.
- **Aislamiento de `expected.json`:** `expected.json` dentro de `demo/dataset/brumaveta-raw.zip` jamás debe subirse a Azurite/Blob (`bronze`, `silver`, `gold`, `evidencia`) ni exponerse al contexto o herramientas del agente. Solo lo leen `app/tests/` y `EvaluationGate`.
- **Confirmación antes de instalar software del sistema:** si faltan Python 3.12+, `uv`, Podman/Docker o WSL 2, informa al usuario qué falta y qué instalador se ejecutará antes de modificar el sistema.
- **Modo de pruebas vs. LLM real:**
  - Por defecto (`LLM_PROVIDER=mock`), toda la infraestructura, el pipeline, la API, `/graph` y `pytest` se validan a `$0` USD sin API keys externas.
  - Para replicar el experimento con **Claude Haiku 5.5**, pide al usuario que coloque su `ANTHROPIC_API_KEY` en `app/.env` (o las credenciales del proveedor elegido: `azure_foundry`, `gemini`, `vertex`, `vercel`).

## Decisiones técnicas fijas

- **Código aislado en `app/`**, 100% Python 3.12+ gestionado con `uv` (`pyproject.toml` + `uv.lock`).
- **Stack técnico:** FastAPI (API + SSE + UI), **Pydantic AI** (harness multi-proveedor configurable por `.env`), DuckDB + `dbt-duckdb` sobre Parquet, PostgreSQL 16, Azurite (emulador Azure Blob), `RDFLib` + `pySHACL` + `TriG` + `PROV-O` y **Langfuse v4** opcional vía OpenTelemetry OTLP.
- **Podman en Windows:** `app/compose.yaml` utiliza **volúmenes nombrados** (`azuritedata`, `pgdata`) para evitar corrupción de PostgreSQL en bind mounts de Windows. Usa `podman-compose` (con guion) como comando principal, construyendo primero las imágenes locales con `podman build` y levantando con `podman-compose up -d --no-build`.
- **Integridad de datos y permisos:** mantener bitemporalidad estricta (`effective_at`, `known_at`, `extracted_at`), aritmética decimal/entera exacta, validación `pySHACL` bloqueante y RBAC estricto (`Finanzas`, `Compras`, `Marketing`, `Soporte`).
