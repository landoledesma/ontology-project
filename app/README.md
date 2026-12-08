# Ecommerce Ontology · Company Brain PoC (`app/`) — Guía de Arranque y Verificación

> **Audiencia:** Desarrolladores humanos, **agentes de IA** y equipos **humano-agente** que descargan este repositorio en una máquina nueva para instalar prerrequisitos, levantar Podman/Docker (incluido Azurite, PostgreSQL y Langfuse v4), poblar datos/ontología, correr `pytest` y replicar los experimentos con LLM real (Claude Haiku 5.5 u otro proveedor).

---

## Qué viene en Git vs. qué se crea en local

Al clonar el repositorio **ya tienes** el código Python (`packages/core`, `services/pipeline`, `services/worker`, `services/api`, `tests/`), las definiciones de Compose (`compose.yaml`, `compose.langfuse.yaml`), el dataset fuente (`../demo/dataset/brumaveta-raw.zip`) y los reportes históricos (`../implementation/reporte-experimento-haiku-5-5.html` y `../implementation/bitacora/*.json`).

Por diseño (`.gitignore`), **no existen** al clonar y se crean en local al seguir esta guía:
- `app/.env` (credenciales LLM y configuración local — **nunca subir a Git**).
- `app/.venv/`, `app/.cache/` (Parquet Silver/Gold y DuckDB), `app/.local_storage/`, `dbt_project/target/` y `dbt_project/logs/`.
- Los volúmenes persistentes de contenedores (`azuritedata`, `pgdata` y volúmenes de Langfuse v4).

---

## Imágenes de contenedores requeridas

Al ejecutar la Fase 4, Podman/Docker descargará automáticamente estas imágenes oficiales (y construirá 3 imágenes locales basadas en `python:3.12-slim`):

| Stack | Servicio | Imagen | Puerto |
| :--- | :--- | :--- | :--- |
| **Base (`compose.yaml`)** | `azurite` | `mcr.microsoft.com/azure-storage/azurite:3.33.0` | `10000` |
| **Base (`compose.yaml`)** | `postgres` | `docker.io/library/postgres:16-alpine` | `5432` |
| **Base (`compose.yaml`)** | `pipeline-job`, `api`, `worker` | Construcción local sobre `docker.io/library/python:3.12-slim` | `8000` (`api`) |
| **Observabilidad opcional (`compose.langfuse.yaml`)** | `langfuse-web` | `docker.io/langfuse/langfuse:4` | `3000` |
| **Observabilidad opcional (`compose.langfuse.yaml`)** | `langfuse-worker` | `docker.io/langfuse/langfuse-worker:4` | — |
| **Observabilidad opcional (`compose.langfuse.yaml`)** | `langfuse-clickhouse` | `docker.io/clickhouse/clickhouse-server:25.12-alpine` | interno (`8123`/`9000`) |
| **Observabilidad opcional (`compose.langfuse.yaml`)** | `langfuse-redis` | `docker.io/library/redis:7-alpine` | interno (`6379`) |
| **Observabilidad opcional (`compose.langfuse.yaml`)** | `langfuse-minio` | `cgr.dev/chainguard/minio:latest` | interno (`9000`/`9001`) |

---

## Protocolo autónomo para Humanos y Agentes de IA

Si estás preparando este proyecto en una máquina nueva (o eres un agente de IA guiando la réplica), sigue **en orden** las fases **1 → 6**. No asumas que nada está instalado ni corriendo: **verifica primero cada paso con comandos reales**.

### Fase 1 · Diagnóstico del entorno (solo lectura)

Ejecuta las comprobaciones iniciales antes de instalar o levantar servicios:

1. **Herramientas base:**
   - `python --version` → debe ser **3.12+** (ver `pyproject.toml`).
   - `uv --version` → gestor de entorno y dependencias Python.
   - `podman --version` y `podman-compose --version` *(o `docker --version` y `docker compose version` como alternativa compatible)*.
   - **En Windows con Podman:** si `podman` o `podman-compose` no están en `PATH` de la sesión actual, busca en `"$env:LOCALAPPDATA\Programs\Podman"` y `"$env:USERPROFILE\.local\bin"`.
2. **Motor de contenedores activo:**
   - Ejecuta `podman info` y `podman ps` *(o `docker info` / `docker ps`)*.
   - En Windows/macOS con Podman, si falla por máquina apagada, revisa `podman machine list`.
3. **Integridad del dataset fuente:**
   - Desde `app/`:
     ```powershell
     python -B ..\demo\herramientas\verify_dataset.py ..\demo\dataset\brumaveta-raw.zip
     ```
   - Debe devolver `"status": "valid"`.
4. **Puertos locales disponibles:**
   - Stack base: `10000` (Azurite), `5432` (PostgreSQL), `8000` (FastAPI).
   - Stack Langfuse v4 (opcional): `3000` (Langfuse Web).

---

### Fase 2 · Si falta algún requisito (informar, instalar y re-validar)

**Regla para agentes de IA:** antes de instalar software a nivel sistema (Python, Podman/Docker, WSL 2) o reiniciar una máquina virtual, **informa al usuario exactamente qué falta, por qué se necesita y qué comando/instalador se va a ejecutar** para obtener su confirmación.

Guía de instalación por componente faltante:

- **`uv`:**
  - Windows (PowerShell): `winget install --id astral-sh.uv -e` (o instalador oficial de `astral.sh/uv`).
  - macOS / Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`
- **Python 3.12+:**
  - Con `uv` ya instalado: `uv python install 3.12`
  - O en Windows: `winget install --id Python.Python.3.12 -e`
- **Podman + Podman Compose (preferido en Windows):**
  - Instalar Podman: `winget install --id RedHat.Podman -e` (o Podman Desktop).
  - Inicializar y arrancar la VM WSL 2 (si `podman machine list` está vacía o `Stopped`):
    ```powershell
    podman machine init
    podman machine start
    ```
  - Instalar `podman-compose` (usar siempre el binario **`podman-compose`** con guion, no `podman compose` con espacio):
    ```powershell
    uv tool install podman-compose
    uv tool update-shell
    ```
- **Alternativa Docker:** Si ya tienes **Docker Desktop** corriendo en lugar de Podman, los mismos archivos `compose.yaml` y `compose.langfuse.yaml` funcionan con `docker compose`.

Al terminar cualquier instalación, **vuelve a ejecutar los checks de la Fase 1** (`python --version`, `uv --version`, `podman ps`, `podman-compose --version`) y confirma que todos responden sin error antes de continuar.

---

### Fase 3 · Dependencias Python y archivo `.env` (LLM + Langfuse)

Desde `app/`:

1. **Instalar entorno virtual reproducible:**
   ```powershell
   uv sync
   ```
2. **Crear `.env` si no existe:**
   ```powershell
   Copy-Item .env.example .env
   ```
   *(En macOS/Linux: `cp .env.example .env`. Nunca subas `.env` a Git.)*
3. **Elegir modo de LLM en `app/.env`:**
   - **Modo offline / pruebas (`$0` USD — por defecto):**
     ```env
     LLM_PROVIDER=mock
     LLM_MODEL=mock-analyst-v1
     ```
     Todo el stack, la API, la interfaz web, `/graph` y toda la suite `pytest` funcionan sin API keys externas.
   - **Modo experimento principal (Anthropic · Claude Haiku 5.5):**
     Para replicar el experimento documentado en el reporte (`9/9` PASS canónico, `9/9` PASS ambiguo, `16/16` en `Q01`–`Q16`), necesitas una API key de Anthropic:
     ```env
     LLM_PROVIDER=anthropic
     ANTHROPIC_API_KEY=<tu_anthropic_api_key>
     ANTHROPIC_MODEL=claude-haiku-5-5
     ANTHROPIC_PROMPT_CACHE=5m
     ```
   - **Cambiar a cualquier otro proveedor sin tocar código (p. ej. fork empresarial):**
     - **Azure AI Foundry:** `LLM_PROVIDER=azure_foundry` + `AZURE_FOUNDRY_ENDPOINT`, `AZURE_FOUNDRY_API_KEY`, `AZURE_FOUNDRY_DEPLOYMENT`, `AZURE_FOUNDRY_API_VERSION`, `AZURE_FOUNDRY_API_FORMAT=auto`.
     - **Google AI Studio (Gemini):** `LLM_PROVIDER=gemini` + `GEMINI_API_KEY`, `GEMINI_MODEL=gemini-4-hydrogen`, `GEMINI_THINKING_LEVEL=low`.
     - **Google Vertex AI:** `LLM_PROVIDER=vertex` + `VERTEX_PROJECT_ID`, `VERTEX_LOCATION`, `VERTEX_MODEL`.
     - **Vercel AI Gateway:** `LLM_PROVIDER=vercel` + `VERCEL_AI_GATEWAY_API_KEY`, `VERCEL_AI_GATEWAY_MODEL`.
4. **Si se va a levantar Langfuse v4 local (`compose.langfuse.yaml`):**
   Asegura estas líneas en `app/.env`:
   ```env
   LANGFUSE_HOST=http://127.0.0.1:3000
   LANGFUSE_PUBLIC_KEY=pk-lf-ecom-ontology-brumaveta-local
   LANGFUSE_SECRET_KEY=sk-lf-ecom-ontology-brumaveta-local
   ```

---

### Fase 4 · Levantar infraestructura en contenedores

> **Regla crítica en Windows:** `compose.yaml` usa **volúmenes nombrados** (`azuritedata`, `pgdata`) para evitar corrupción de PostgreSQL en bind mounts de Windows. No los cambies a rutas locales del host.

Desde `app/`:

- **Paso previo (construir las 3 imágenes locales con `podman build`):**
  *(En Windows, `podman-compose --build` puede fallar al resolver subrutas de `Dockerfile`; construirlas directo con `podman build` evita ese error en instalaciones nuevas y tras editar código).*
  ```powershell
  podman build -f services/pipeline/Dockerfile -t ecommerce-ontology-pipeline:local .
  podman build -f services/api/Dockerfile -t ecommerce-ontology-api:local .
  podman build -f services/worker/Dockerfile -t ecommerce-ontology-worker:local .
  ```
- **Opción A · Stack base (Azurite + PostgreSQL + FastAPI + Worker):**
  ```powershell
  podman-compose up -d --no-build
  ```
- **Opción B · Stack base + Langfuse v4 self-hosted (observabilidad y trazas):**
  Si es la primera vez que levantas Langfuse sobre un Postgres nuevo, crea primero la base `langfuse` dentro de `ecommerce-ontology-postgres`:
  ```powershell
  podman-compose up -d --no-build postgres
  podman exec ecommerce-ontology-postgres psql -U ecommerce_ontology -d postgres -c "CREATE DATABASE langfuse;"
  podman-compose -f compose.yaml -f compose.langfuse.yaml up -d --no-build
  ```
  *(Incluye Langfuse v4, ClickHouse `25.12-alpine`, Redis `7-alpine` con `--maxmemory-policy noeviction` y MinIO. `observability.py` envía trazas por OTLP v4 `/api/public/otel/v1/traces` y scores vía `/api/public/scores`. Nota: si en la máquina existían volúmenes previos de Langfuse v3, bórralos o migra antes de arrancar v4).*

**Comprobación obligatoria de salud:**
- Esperar hasta que `podman ps` muestre `healthy` / `Up` en `ecommerce-ontology-azurite`, `ecommerce-ontology-postgres`, `ecommerce-ontology-api` y `ecommerce-ontology-worker`.
- Verificar HTTP:
  - API Ecommerce Ontology: `http://127.0.0.1:8000/health` → debe responder `{"status":"ok","postgres":true,"storage":true,...}`.
  - Si levantaste Langfuse v4: `http://127.0.0.1:3000/api/public/health` → debe responder `{"status":"OK", ...}`.

---

### Fase 5 · Poblar datos, ontología y ejecutar verificación completa

Con `azurite` y `postgres` arriba, ejecuta desde `app/`:

1. **Correr el pipeline completo (migraciones + Bronze + Silver + Gold `dbt-duckdb` + Ontología `TriG` + validación `pySHACL`):**
   ```powershell
   uv run python -m ecommerce_ontology_pipeline.cli run-all
   ```
   *(Alternativa en contenedor: `podman-compose --profile pipeline run --rm pipeline-job`.)*

2. **Correr la suite completa de pruebas (`pytest`):**
   ```powershell
   uv run pytest -v
   ```
   - Debe finalizar con **100% de pruebas en verde** cubriendo Bloques 1, 2, 3A, 3B y 4 E2E.

3. **Verificar interfaces vivas:**
   - Demo Web + SSE: `http://127.0.0.1:8000/`
   - Explorador del Grafo Ontológico (esquema + cortes `14:00` / `18:30 UTC` + RBAC): `http://127.0.0.1:8000/graph`
   - Reporte visual del experimento: `http://127.0.0.1:8000/report`
   - Langfuse v4 UI (si se levantó): `http://127.0.0.1:3000`
     - Credenciales bootstrap definidas en `compose.langfuse.yaml`:
       - **Email:** `admin@ecommerce-ontology.local`
       - **Contraseña:** `EcomOntologyDev2026!`
     - Proyecto inicial: `brumaveta-poc` (`Taller Brumaveta PoC`).

---

### Fase 6 · Reporte y comandos para replicar el experimento

Cuando las Fases 1 a 5 estén en verde, reporta un resumen breve con:
1. Qué componentes quedaron instalados/verificados (`python`, `uv`, `podman`/`podman-compose` o `docker`).
2. Qué contenedores están arriba y sus URLs activas (`8000`, `/graph`, `/report`, y `3000` si aplica).
3. El resultado literal de `run-all` y `uv run pytest -v`.
4. Si está listo en modo `mock` o con qué proveedor LLM real quedó configurado.

#### Comandos útiles con el PoC operativo

- **Hacer una pregunta puntual por CLI (Claude Haiku 5.5 o el proveedor activo en `.env`):**
  ```powershell
  uv run python -m ecommerce_ontology_worker.cli ask "¿Cómo le fue a mi negocio este mes y qué requiere atención hoy?" --role Finanzas --cut 2026-11-23T18:30:00Z --mode ontologia --provider anthropic --model claude-haiku-5-5
  ```
- **Correr batería canónica A/B (9 casos) + 16 preguntas (`EvaluationGate`):**
  ```powershell
  uv run python -m ecommerce_ontology_worker.cli eval --full --ab-all --provider anthropic --model claude-haiku-5-5
  ```
- **Correr batería A/B de preguntas ambiguas estilo fundador:**
  ```powershell
  uv run python -m ecommerce_ontology_worker.cli eval --ambiguous --provider anthropic --model claude-haiku-5-5
  ```
- **Probar las mismas baterías con Azure AI Foundry (u otro proveedor configurado en `.env`):**
  ```powershell
  uv run python -m ecommerce_ontology_worker.cli eval --full --ab-all --provider azure_foundry --model claude-haiku-5-5
  ```
- **Límite de tokens (*circuit breaker*):** por defecto es **`300,000` tokens** por ejecución (`AGENT_MAX_TOKENS=300000` en `.env`), ajustable por CLI con `--max-tokens <N>` (`0` desactiva el tope para experimentos sin corte).
- **REPL interactivo:**
  ```powershell
  uv run python -m ecommerce_ontology_worker.cli repl
  ```

---

## Solución rápida de problemas frecuentes

- **`podman` o `podman-compose` no se reconoce en Windows:** abre una terminal nueva tras instalar o agrega `$env:LOCALAPPDATA\Programs\Podman` y `$env:USERPROFILE\.local\bin` al `PATH` de la sesión.
- **Puerto `5432`, `8000` o `3000` ocupado:** detén servicios locales previos de PostgreSQL/Langfuse o ajusta el puerto en `compose.yaml` / `compose.langfuse.yaml` y `.env`.
- **Langfuse muestra `$0` en USD para un modelo nuevo (ej. `claude-haiku-5-5`):** el gasto real se guarda en el atributo `operation.cost` del span y en los reportes JSON del evaluador; si quieres ver el costo automático en la UI de Langfuse, registra el modelo personalizado (`claude-haiku-5-5`, `$0.10` input / `$0.50` output por 1M) en **Settings → Models** dentro de Langfuse.
- **`test_bloque_04_e2e.py` falla por API no lista:** confirma que `ecommerce-ontology-api` y `ecommerce-ontology-worker` estén corriendo (`podman ps`) y que `http://127.0.0.1:8000/health` responda `200`.
