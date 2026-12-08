# Ecommerce Ontology · Company Brain PoC

Prueba de concepto *open source* y 100% reproducible de un **Company Brain** basado en **ontología RDF/TriG + validación SHACL + procedencia PROV-O + modelos analíticos `dbt-duckdb` sobre Parquet + arnés de agentes en `Pydantic AI` y `FastAPI`**.

El repositorio incluye un dataset sintético completo de una marca ficticia de joyería (**Taller Brumaveta**, 100% ficticia: pedidos, clientes, proveedores, facturas, PDFs, correos operativos y tickets generados por simulación determinista) junto con una suite de evaluación A/B que compara el enfoque **con ontología (`ontologia`)** frente a un baseline **Text-to-SQL (`text_to_sql`)**.

> **Para agentes de IA y equipos humano-agente:** si clonaste este repositorio para levantar el PoC y replicar el experimento de forma autónoma, sigue [AGENTS.md](./AGENTS.md) y el protocolo paso a paso en [app/README.md](./app/README.md) (Fases 1 a 6).

---

## Qué demuestra este PoC

- **Bitemporalidad estricta (`effective_at`, `known_at`, `extracted_at`):** dos cortes reproducibles (`2026-11-23T14:00:00Z` y `2026-11-23T18:30:00Z`). Cargar el delta de las 18:30 nunca altera cifras ni citas del corte de las 14:00.
- **Compuerta ontológica bloqueante (`RDFLib` + `pySHACL` + `PROV-O`):** ningún grafo nombrado en `TriG` se publica si viola una restricción SHACL (ej. doble ETA vigente o evidencia faltante).
- **Control de acceso por rol (RBAC):** cuatro roles estrictos (`Finanzas`, `Compras`, `Marketing`, `Soporte`) verificados antes de invocar herramientas y auditados en PostgreSQL.
- **Evaluación A/B verificable (`EvaluationGate`):** comparativa reproducible entre `ontologia` y `text_to_sql` con `expected.json` aislado del agente.
- **Desacoplamiento local ↔ nube empresarial:** diseñado para correr 100% en local con **Podman** (o Docker) y migrarse a recursos empresariales (Azure Blob Storage, Azure PostgreSQL, Azure AI Foundry / Vertex / Vercel AI Gateway, Entra ID y Key Vault) cambiando únicamente variables de entorno.

### Resultados de referencia del experimento (`Claude Haiku 5.5`)

Resultados obtenidos sobre el dataset sintético con `LLM_PROVIDER=anthropic` (`claude-haiku-5-5`) y trazados en **Langfuse** (detalle completo en [implementation/reporte-experimento-haiku-5-5.html](./implementation/reporte-experimento-haiku-5-5.html) y [implementation/bitacora/experimento-haiku-5-5-langfuse.md](./implementation/bitacora/experimento-haiku-5-5-langfuse.md)):

| Batería de evaluación | Modo `ontologia` | Baseline `text_to_sql` | Costo promedio (`ontologia`) |
| :--- | :--- | :--- | :--- |
| **Batería canónica A/B (9 casos de control)** | **9/9 PASS (100%)** | 2/9 PASS (22.2%) | ~\$0.0040 USD / consulta |
| **Preguntas de negocio (`Q01`–`Q16`)** | **16/16 OK (100%)** | — | ~\$0.0040 USD / consulta |
| **Preguntas ambiguas estilo fundador (sin IDs ni SKUs)** | **9/9 PASS (100%, 38/38 checks)** | 0/9 PASS (0%, 6/38 checks) | ~\$0.0038 USD / consulta |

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
| `postgres` | `docker.io/library/postgres:16-alpine` | `5432` | Catálogo, versiones de ontología, cola de trabajos, créditos y auditoría RBAC |
| `pipeline-job` | Local (`python:3.12-slim` → `ecommerce-ontology-pipeline:local`) | — | Ingesta Bronze, transformación Silver/Gold (`dbt-duckdb`) y publicación RDF/SHACL |
| `api` | Local (`python:3.12-slim` → `ecommerce-ontology-api:local`) | `8000` | FastAPI + Demo Web/SSE (`/`), Explorador de Grafo (`/graph`) y Reporte (`/report`) |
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

## Proveedores de LLM (Claude Haiku 5.5 y cambio multi-proveedor)

El arnés (`Pydantic AI` + `ModelFactory`) permite cambiar de proveedor **sin modificar el código del agente**, editando únicamente `app/.env` (copiado desde [app/.env.example](./app/.env.example); nunca subas `.env` a Git):

| Modo / Proveedor | `LLM_PROVIDER` | Variables mínimas en `app/.env` | Cuándo usarlo |
| :--- | :--- | :--- | :--- |
| **Offline determinista (`$0` USD)** | `mock` *(default)* | `LLM_MODEL=mock-analyst-v1` | Validar el stack completo, UI, `/graph` y toda la suite `pytest` sin API keys |
| **Anthropic Direct (experimento principal)** | `anthropic` | `ANTHROPIC_API_KEY=...`, `ANTHROPIC_MODEL=claude-haiku-5-5` | Replicar exactamente el experimento publicado con **Claude Haiku 5.5** |
| **Azure AI Foundry (empresarial)** | `azure_foundry` | `AZURE_FOUNDRY_ENDPOINT`, `AZURE_FOUNDRY_API_KEY`, `AZURE_FOUNDRY_DEPLOYMENT`, `AZURE_FOUNDRY_API_VERSION` | Despliegue en suscripción Azure corporativa (soporta modelos Claude y OpenAI) |
| **Google AI Studio (Gemini)** | `gemini` | `GEMINI_API_KEY=...`, `GEMINI_MODEL=gemini-4-hydrogen`, `GEMINI_THINKING_LEVEL=low` | Pruebas directas con Gemini Developer API |
| **Google Vertex AI (empresarial)** | `vertex` | `VERTEX_PROJECT_ID`, `VERTEX_LOCATION`, `VERTEX_MODEL` | Entornos corporativos en Google Cloud |
| **Vercel AI Gateway** | `vercel` | `VERCEL_AI_GATEWAY_API_KEY`, `VERCEL_AI_GATEWAY_MODEL` | Enrutamiento centralizado multi-modelo |

---

## Arranque rápido (desde cero)

Para la guía detallada con diagnóstico de prerrequisitos y solución de problemas (ideal para agentes de IA), consulta **[app/README.md](./app/README.md)**.

### 1. Verificar integridad del dataset sintético

```powershell
python -B .\demo\herramientas\verify_dataset.py .\demo\dataset\brumaveta-raw.zip
```

Debe devolver `"status": "valid"`.

### 2. Instalar dependencias Python y configurar `.env`

```powershell
cd app
uv sync
Copy-Item .env.example .env
```

- Déjalo con `LLM_PROVIDER=mock` para probar todo gratis (`$0` USD), **o**
- Para replicar el experimento con **Claude Haiku 5.5**, edita `app/.env` y configura:
  ```env
  LLM_PROVIDER=anthropic
  ANTHROPIC_API_KEY=<tu_api_key_de_anthropic>
  ANTHROPIC_MODEL=claude-haiku-5-5
  ```
- Si además levantarás **Langfuse v4** local, descomenta/establece en `app/.env`:
  ```env
  LANGFUSE_HOST=http://127.0.0.1:3000
  LANGFUSE_PUBLIC_KEY=pk-lf-ecom-ontology-brumaveta-local
  LANGFUSE_SECRET_KEY=sk-lf-ecom-ontology-brumaveta-local
  ```

### 3. Construir imágenes locales y levantar contenedores

Desde `app/` (con Podman; si usas Docker Desktop, sustituye `podman` por `docker` y `podman-compose` por `docker compose`):

```powershell
# Construir las 3 imágenes Python locales
podman build -f services/pipeline/Dockerfile -t ecommerce-ontology-pipeline:local .
podman build -f services/api/Dockerfile -t ecommerce-ontology-api:local .
podman build -f services/worker/Dockerfile -t ecommerce-ontology-worker:local .

# Opción A: Stack base (Azurite + PostgreSQL + FastAPI + Worker)
podman-compose up -d --no-build

# Opción B: Stack base + Langfuse v4 self-hosted (primera vez crea la BD langfuse)
podman-compose up -d --no-build postgres
podman exec ecommerce-ontology-postgres psql -U ecommerce_ontology -d postgres -c "CREATE DATABASE langfuse;"
podman-compose -f compose.yaml -f compose.langfuse.yaml up -d --no-build
```

### 4. Ejecutar el pipeline de datos + ontología y validar pruebas

Desde `app/`:

```powershell
# Migraciones Postgres + Bronze + Silver + Gold (dbt-duckdb) + Ontología TriG + validación pySHACL
uv run python -m ecommerce_ontology_pipeline.cli run-all

# Suite completa de pruebas (Bloques 1, 2, 3A, 3B y 4 E2E)
uv run pytest -v
```

### 5. Abrir las interfaces web y replicar el experimento

- **Demo Web + streaming SSE:** `http://127.0.0.1:8000/`
- **Explorador del Grafo Ontológico (esquema + cortes `14:00`/`18:30 UTC` + RBAC):** `http://127.0.0.1:8000/graph`
- **Reporte visual del experimento:** `http://127.0.0.1:8000/report`
- **Langfuse v4 UI (si se levantó):** `http://127.0.0.1:3000` (`admin@ecommerce-ontology.local` / `EcomOntologyDev2026!`)

Comandos CLI para replicar las baterías de evaluación desde `app/`:

```powershell
# Pregunta puntual con Claude Haiku 5.5
uv run python -m ecommerce_ontology_worker.cli ask "¿Cómo le fue a mi negocio este mes y qué requiere atención hoy?" --role Finanzas --cut 2026-11-23T18:30:00Z --mode ontologia --provider anthropic --model claude-haiku-5-5

# Batería canónica A/B (9 casos) + Q01–Q16
uv run python -m ecommerce_ontology_worker.cli eval --full --ab-all --provider anthropic --model claude-haiku-5-5

# Batería A/B de preguntas ambiguas estilo fundador
uv run python -m ecommerce_ontology_worker.cli eval --ambiguous --provider anthropic --model claude-haiku-5-5

# REPL interactivo
uv run python -m ecommerce_ontology_worker.cli repl
```

*(Para correr las mismas baterías contra otro proveedor —por ejemplo `azure_foundry`, `gemini`, `vertex`, `vercel` o `mock`— cambia únicamente `--provider` y `--model`, junto con las credenciales en `app/.env`.)*

---

## Adaptación a un entorno empresarial (Fork Guide)

Si haces un *fork* de este repositorio para conectarlo a recursos corporativos (p. ej. Azure), el código está separado por puertos/adaptadores en `app/packages/core/`:

| Capa | Local (este PoC) | Entorno empresarial | Qué cambiar |
| :--- | :--- | :--- | :--- |
| **Object Storage** | Azurite (`compose.yaml`) | Azure Blob Storage | `AZURE_STORAGE_CONNECTION_STRING` (o Managed Identity en `storage.py`) |
| **PostgreSQL** | `postgres:16-alpine` | Azure Database for PostgreSQL Flexible Server | `DATABASE_URL` |
| **LLM** | Anthropic (`claude-haiku-5-5`) / `mock` | Azure AI Foundry / Vertex AI / Gateway corporativo | `LLM_PROVIDER` y credenciales del proveedor en variables de entorno / Key Vault |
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
├── app/                          # Código fuente 100% Python + Compose + tests
│   ├── README.md                 # Runbook autónomo Fases 1–6 (humanos y agentes)
│   ├── .env.example              # Plantilla de configuración (sin secretos)
│   ├── compose.yaml              # Stack base (Azurite, Postgres, pipeline, API, worker)
│   ├── compose.langfuse.yaml     # Stack opcional Langfuse v4 + ClickHouse + Redis + MinIO
│   ├── pyproject.toml & uv.lock  # Dependencias reproducibles
│   ├── packages/core/            # Contratos Pydantic, StoragePort, DB, Auth, Observability
│   ├── services/pipeline/        # Bronze, Silver/Gold (dbt-duckdb), Ontología TTL/SHACL/TriG
│   ├── services/worker/          # Harness Pydantic AI, ModelFactory, glosario, EvaluationGate, REPL
│   ├── services/api/             # FastAPI, SSE, Web UI, explorador /graph y /report
│   └── tests/                    # Suite de pruebas (Bloques 1–4 E2E)
├── arquitectura-azure/           # Diagramas SVG + Excalidraw de arquitectura candidata en Azure
├── demo/                         # Dataset sintético (brumaveta-raw.zip), 7 PDFs, preguntas y herramientas
├── docs/                         # Diseño de pipeline (steps.md), arnés (harness.md) y 9 casos de control
└── implementation/               # SPEC.md, ESTADO.md, bitácoras de cierre y reportes del experimento
```

## Índice de documentación

- [Runbook de instalación, contenedores y verificación (`app/README.md`)](./app/README.md)
- [Especificación técnica (`implementation/SPEC.md`)](./implementation/SPEC.md)
- [Estado y resumen de validación (`implementation/ESTADO.md`)](./implementation/ESTADO.md)
- [Reporte visual del experimento con Claude Haiku 5.5](./implementation/reporte-experimento-haiku-5-5.html)
- [Demo, dataset sintético y regeneración (`demo/README.md`)](./demo/README.md)
- [Preguntas de negocio y casos de control (`demo/preguntas.md`)](./demo/preguntas.md)
- [Arquitectura candidata en Azure (`arquitectura-azure/README.md`)](./arquitectura-azure/README.md)
- [Diseño del pipeline (`docs/steps.md`)](./docs/steps.md) · [Diseño del arnés (`docs/harness.md`)](./docs/harness.md) · [Casos 1–9 (`docs/casos/README.md`)](./docs/casos/README.md)
