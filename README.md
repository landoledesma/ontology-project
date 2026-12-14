# Ecommerce Ontology · Company Brain PoC

Prueba de concepto *open source* y 100% reproducible de un **Company Brain** basado en **ontología de grafo único por tenant en PostgreSQL 16 + Apache AGE 1.5.0 (`openCypher`) con SCD Tipo 2 + validación transaccional bloqueante + procedencia `PROV-O` + modelos analíticos `dbt-duckdb` sobre Parquet + arnés de agentes en `Pydantic AI` (6 primitivas semánticas genéricas) y `FastAPI`**.

El repositorio incluye un dataset sintético completo de una marca ficticia de joyería (**Taller Brumaveta**, 100% ficticia: pedidos, clientes, proveedores, facturas, PDFs, correos operativos, políticas y tickets generados por simulación determinista) junto con un **benchmark justo de 3 vías** (`ontologia` vs. `text_to_sql_gold` con acceso a la capa semántica Gold sin grafos ni documentos vs. `text_to_sql_silver`) evaluado con guardrails de código y juez LLM ligero.

> **Para agentes de IA y equipos humano-agente:** si clonaste este repositorio para levantar el PoC, hacerle preguntas a la ontología o replicar el experimento de forma autónoma, sigue [AGENTS.md](./AGENTS.md) y el punto de entrada directo en [app/README.md](./app/README.md) (`scripts/bootstrap.ps1` + `cli doctor` + `cli run-experiment`).

---

## Qué demuestra este PoC (v3 · Arquitectura Empresarial)

- **Grafo único por tenant + SCD Tipo 2 (`tenant_taller_brumaveta` en Apache AGE 1.5.0):** evolución histórica de nodos y aristas con `valid_from` / `valid_to` (cero `DROP+CREATE`, cero duplicación), modo operativo por defecto «Vigente (hoy)» y auditoría bitemporal `as_of` reproducible (`2026-11-23T14:00:00Z` vs. `2026-11-23T18:30:00Z`).
- **Compuerta de integridad transaccional bloqueante (`graph_validator.py` + `PROV-O`):** ningún lote se publica en PostgreSQL/AGE si viola invariantes SCD2, cardinalidades (ej. doble ETA vigente) o evidencia faltante (`ROLLBACK` automático).
- **6 primitivas semánticas genéricas (cero acordeón):** el agente con ontología no usa herramientas *hardcoded* por caso; compone consultas genéricas sobre catálogo semántico, grafo openCypher, búsqueda documental deduplicada (`ontology.evidence_index` con FTS + `pg_trgm`), SQL de solo lectura sobre Gold y simulador genérico.
- **Control de acceso por rol (RBAC):** cuatro roles estrictos (`Finanzas`, `Compras`, `Marketing`, `Soporte`) verificados antes de invocar herramientas y auditados en PostgreSQL.
- **Benchmark justo de 3 vías + Holdout + Juez híbrido (`run-experiment`):** compara `ontologia`, `text_to_sql_gold` y `text_to_sql_silver` con prompt 100% simétrico (sin horas hardcodeadas ni spoilers) y `expected.json` aislado del agente.
- **Desacoplamiento local ↔ nube empresarial:** corre 100% en local con **Podman** (o Docker) —**48/48 tests pasando** en modo determinista `mock` a `$0` USD— y migra a Azure (Azure Blob Storage, Azure PostgreSQL con AGE, Azure AI Foundry / Vertex / Vercel AI Gateway, Entra ID y Key Vault) cambiando únicamente variables de entorno.

### Resultados de referencia del benchmark justo v3 (Holdout 1:1 · 7 preguntas sin spoilers)

Evaluación híbrida (guardrails de código + juez ligero `claude-sonnet-5-5`) trazada en **Langfuse v4** sobre el grafo único SCD2 ([Dashboard interactivo comparativo](./implementation/dashboard-comparativo-modelos-ontologia.html) · [Detalle en ejemplos-experimentos/](./implementation/ejemplos-experimentos/README.md)):

| Modelo | Con Ontología v3 (`ontologia`) | Sin Ontología · Gold SQL (`text_to_sql_gold`) | Sin Ontología · Silver SQL (`text_to_sql_silver`) | Fugas temporales (`ontologia`) |
| :--- | :--- | :--- | :--- | :--- |
| **Claude Opus 5.5** | **7/7 (100.0%)** · `\$0.7407` | 4/7 (57.1%) · `\$0.9816` | — | **0/7** |
| **Claude Sonnet 5.5** | **7/7 (100.0%)** · `\$0.3767` *(2× más barato)* | 3/7 (42.9%) · `\$0.4471` | — | **0/7** |
| **Claude Haiku 5.5** | **6/7 (85.7%)** · `\$0.0180` *(41× más barato que Opus)* | 4/7 (57.1%) · `\$0.0706` | 3/7 (42.9%) · `\$0.0361` | **0/7** |

En la batería **Ambiguous (9 preguntas estilo fundador)** con `Claude Haiku 5.5`: `ontologia` obtuvo **7/9** (`9/9` sin fuga temporal, `\$0.0403`) vs. `text_to_sql_gold` **4/9** (`\$0.0318`) vs. `text_to_sql_silver` **0/9** (`\$0.0438`).

---

## Prerrequisitos e imágenes de contenedores

### 1. Software local necesario

| Herramienta | Versión mínima | Uso |
| :--- | :--- | :--- |
| **Python** | `3.12+` | Runtime del pipeline, worker, API y pruebas |
| **`uv`** | `0.5+` | Gestor reproducible de entorno virtual y dependencias (`uv.lock`) |
| **Podman + `podman-compose`** *(o Docker Desktop + `docker compose`)* | Podman `5+` / Docker `24+` | Ejecución de contenedores locales (en Windows usar **`podman-compose`** con guion) |

### 2. Imágenes de contenedores que descarga o construye el proyecto

**Stack base (`app/compose.yaml`):**

| Servicio | Imagen | Puerto local | Propósito |
| :--- | :--- | :--- | :--- |
| `azurite` | `mcr.microsoft.com/azure-storage/azurite:3.33.0` | `10000` | Emulador 1:1 de Azure Blob Storage (`bronze`, `silver`, `gold`, `evidencia`) |
| `postgres` | `docker.io/apache/age:release_PG16_1.5.0` | `5432` | PostgreSQL 16 + Apache AGE 1.5.0 (`openCypher` SCD2), `evidence_index`, cola, créditos y auditoría RBAC |
| `pipeline-job` | Local (`python:3.12-slim` → `ecommerce-ontology-pipeline:local`) | — | Ingesta Bronze, transformación Silver/Gold (`dbt-duckdb`), publicación incremental SCD2 en AGE y validación bloqueante |
| `api` | Local (`python:3.12-slim` → `ecommerce-ontology-api:local`) | `8000` | FastAPI + Demo Web/SSE (`/`), Explorador de Grafo y Delta SCD2 (`/graph`) y Reporte (`/report`) |
| `worker` | Local (`python:3.12-slim` → `ecommerce-ontology-worker:local`) | — | Worker `Pydantic AI` que consume la cola de PostgreSQL |

**Stack opcional de observabilidad (`app/compose.langfuse.yaml` — Langfuse v4 self-hosted):**

| Servicio | Imagen | Puerto local | Propósito |
| :--- | :--- | :--- | :--- |
| `langfuse-web` | `docker.io/langfuse/langfuse:4` | `3000` | Interfaz web de trazas OTLP, costos y scores (`admin@ecommerce-ontology.local`) |
| `langfuse-worker` | `docker.io/langfuse/langfuse-worker:4` | — | Procesamiento asíncrono de eventos y trazas |
| `langfuse-clickhouse` | `docker.io/clickhouse/clickhouse-server:25.12-alpine` | interno (`8123`/`9000`) | Almacén analítico de trazas de Langfuse v4 |
| `langfuse-redis` | `docker.io/library/redis:7-alpine` | interno (`6379`) | Cola interna de Langfuse (`--maxmemory-policy noeviction`) |
| `langfuse-minio` | `cgr.dev/chainguard/minio:latest` | interno (`9000`/`9001`) | Almacenamiento de eventos/media de Langfuse |

> **Nota para Windows con Podman:** `app/compose.yaml` utiliza **volúmenes nombrados** (`azuritedata`, `pgdata`, etc.) para evitar corrupción de PostgreSQL en bind mounts de Windows.

---

## Proveedores de LLM (multi-proveedor por `.env`)

El arnés (`Pydantic AI` + `ModelFactory`) permite cambiar de proveedor **sin modificar el código del agente**, editando únicamente `app/.env` (copiado desde [app/.env.example](./app/.env.example); nunca subas `.env` a Git):

| Modo / Proveedor | `LLM_PROVIDER` | Variables mínimas en `app/.env` | Cuándo usarlo |
| :--- | :--- | :--- | :--- |
| **Offline determinista (`$0` USD)** | `mock` *(default)* | `LLM_MODEL=mock-analyst-v1` | Validar el stack completo, UI, `/graph` y los 48 tests `pytest` sin API keys |
| **Anthropic Direct (benchmark v3)** | `anthropic` | `ANTHROPIC_API_KEY=...`, `ANTHROPIC_MODEL=claude-haiku-5-5` *(o `claude-sonnet-5-5`, `claude-opus-5-5`)* | Replicar los benchmarks publicados con Prompt Caching |
| **Azure AI Foundry (empresarial)** | `azure_foundry` | `AZURE_FOUNDRY_ENDPOINT`, `AZURE_FOUNDRY_API_KEY`, `AZURE_FOUNDRY_DEPLOYMENT`, `AZURE_FOUNDRY_API_VERSION` | Despliegue en suscripción Azure corporativa (modelos Claude y OpenAI) |
| **Google AI Studio (Gemini)** | `gemini` | `GEMINI_API_KEY=...`, `GEMINI_MODEL=gemini-4-hydrogen`, `GEMINI_THINKING_LEVEL=low` | Pruebas directas con Gemini Developer API |
| **Google Vertex AI (empresarial)** | `vertex` | `VERTEX_PROJECT_ID`, `VERTEX_LOCATION`, `VERTEX_MODEL` | Entornos corporativos en Google Cloud |
| **Vercel AI Gateway** | `vercel` | `VERCEL_AI_GATEWAY_API_KEY`, `VERCEL_AI_GATEWAY_MODEL` | Enrutamiento centralizado multi-modelo |

---

## Arranque rápido (recomendado)

Para la guía detallada con diagnóstico de prerrequisitos y solución de problemas, consulta **[app/README.md](./app/README.md)**.

### Opción 1 · Script determinista en Windows / PowerShell

```powershell
Set-Location app
.\scripts\bootstrap.ps1 -WithLangfuse
```

El script verifica `uv`, sincroniza dependencias, crea `app/.env` si no existe, construye las imágenes locales, levanta Azurite + PostgreSQL/AGE + API + Worker (+ Langfuse v4 si pasas `-WithLangfuse`), corre el pipeline `run-all` y valida la salud del stack.

### Opción 2 · Verificación y ejecución de experimentos por CLI

Desde `app/`:

```powershell
# 1. Suite completa de pruebas offline (48/48 en modo mock, $0 USD)
uv run pytest -v

# 2. Verificar conectividad de infraestructura, grafos AGE y credenciales del proveedor
uv run python -m ecommerce_ontology_worker.cli doctor --provider anthropic

# 3. Hacer una pregunta puntual (modo vigente por defecto o con --cut para auditoría histórica)
uv run python -m ecommerce_ontology_worker.cli ask "¿Cómo le fue a mi negocio este mes y qué requiere atención hoy?" --role Finanzas --mode ontologia --provider anthropic --model claude-haiku-5-5

# 4. Correr el benchmark justo de 3 vías (baterías holdout o ambiguous)
uv run python -m ecommerce_ontology_worker.cli run-experiment --suite holdout --modes ontologia,text_to_sql_gold,text_to_sql_silver --provider anthropic --model claude-haiku-5-5

# 5. REPL interactivo
uv run python -m ecommerce_ontology_worker.cli repl
```

### Interfaces web locales

- **Demo Web + streaming SSE:** `http://127.0.0.1:8000/`
- **Explorador del Grafo Ontológico + Delta SCD2 (`14:00` vs. `18:30 UTC`) + RBAC:** `http://127.0.0.1:8000/graph`
- **Reporte visual del experimento:** `http://127.0.0.1:8000/report`
- **Langfuse v4 UI (si se levantó):** `http://127.0.0.1:3000` (`admin@ecommerce-ontology.local` / `EcomOntologyDev2026!`)

---

## Adaptación a un entorno empresarial (Fork Guide)

El código está separado por puertos/adaptadores en `app/packages/core/`:

| Capa | Local (este PoC) | Entorno empresarial | Qué cambiar |
| :--- | :--- | :--- | :--- |
| **Object Storage** | Azurite (`compose.yaml`) | Azure Blob Storage | `AZURE_STORAGE_CONNECTION_STRING` (o Managed Identity en `storage.py`) |
| **PostgreSQL + Grafo** | `apache/age:release_PG16_1.5.0` | Azure Database for PostgreSQL Flexible Server (con extensión `age` y `pg_trgm`) | `DATABASE_URL` |
| **LLM** | Anthropic (`claude-*-5-5`) / `mock` | Azure AI Foundry / Vertex AI / Gateway corporativo | `LLM_PROVIDER` y credenciales del proveedor en variables de entorno / Key Vault |
| **Autenticación API** | Headers locales (`AUTH_MODE=local_header`) | Microsoft Entra ID (JWT) | `AUTH_MODE=entra_id` y validación JWT en `auth.py` |
| **Observabilidad** | Langfuse v4 self-hosted (`compose.langfuse.yaml`) | Langfuse corporativo / OpenTelemetry / App Insights | `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` o `OTEL_EXPORTER_OTLP_ENDPOINT` |

---

## Estructura del repositorio

```text
.
├── README.md                     # Este punto de entrada
├── AGENTS.md                     # Reglas y protocolo para agentes de IA
├── LICENSE                       # Licencia MIT
├── plan-company-brain.html       # Plan visual de etapas y criterios de aceptación
├── app/                          # Código fuente 100% Python + Compose + scripts + tests
│   ├── README.md                 # Runbook de arranque, doctor y run-experiment
│   ├── .env.example              # Plantilla de configuración (sin secretos)
│   ├── compose.yaml              # Stack base (Azurite, Postgres+AGE, pipeline, API, worker)
│   ├── compose.langfuse.yaml     # Stack opcional Langfuse v4 + ClickHouse + Redis + MinIO
│   ├── pyproject.toml & uv.lock  # Dependencias reproducibles
│   ├── scripts/                  # bootstrap.ps1 y build_experiment_dashboard.py
│   ├── packages/core/            # Contratos Pydantic, StoragePort, DB, PostgresAgeGraphStore, Auth, Observability
│   ├── services/pipeline/        # Bronze, Silver/Gold (dbt-duckdb), publicación SCD2 en AGE, graph_validator
│   ├── services/worker/          # Harness Pydantic AI, 6 primitivas genéricas, semantic_catalog, judge, run-experiment
│   ├── services/api/             # FastAPI, SSE, Web UI, explorador /graph (Delta SCD2) y /report
│   └── tests/                    # Suite de pruebas (Bloques 1–6 + experiment runner: 48 tests)
├── arquitectura-azure/           # Diagramas SVG + Excalidraw de arquitectura candidata en Azure
├── demo/                         # Dataset sintético (brumaveta-raw.zip), 7 PDFs, preguntas y herramientas
├── docs/                         # Diseño de pipeline (steps.md), arnés (harness.md) y 9 casos de control
└── implementation/               # SPEC.md, ESTADO.md, bitácoras, dashboard HTML y ejemplos de experimentos
```

## Índice de documentación

- [Guía de arranque, `bootstrap.ps1` y `run-experiment` (`app/README.md`)](./app/README.md)
- [Dashboard gráfico comparativo de modelos (`Haiku` vs. `Sonnet` vs. `Opus 5.5`)](./implementation/dashboard-comparativo-modelos-ontologia.html)
- [Ejemplos de experimentos v2 y v3 (`implementation/ejemplos-experimentos/`)](./implementation/ejemplos-experimentos/README.md)
- [Especificación técnica (`implementation/SPEC.md`)](./implementation/SPEC.md) · [Estado actual (`implementation/ESTADO.md`)](./implementation/ESTADO.md)
- [Demo, dataset sintético y regeneración (`demo/README.md`)](./demo/README.md) · [Preguntas y casos de prueba (`demo/preguntas.md`)](./demo/preguntas.md)
- [Arquitectura candidata en Azure (`arquitectura-azure/README.md`)](./arquitectura-azure/README.md)
- [Diseño del pipeline (`docs/steps.md`)](./docs/steps.md) · [Diseño del arnés (`docs/harness.md`)](./docs/harness.md) · [Casos 1–9 (`docs/casos/README.md`)](./docs/casos/README.md)
