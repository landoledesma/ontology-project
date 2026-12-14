# Ecommerce Ontology · Company Brain PoC (`app/`) — Guía de Arranque y Ejecución

> **¿Qué es este proyecto?**
> Es una **ontología de e-commerce v3 ya construida y validada (`48/48` tests)** sobre un caso real sintético (**Taller Brumaveta**: Shopify + Amazon US/MX + QuickBooks + Meta/Google Ads + 3PL + soporte + 7 PDFs/correos), persistida en **1 único grafo Apache AGE por empresa (`tenant_taller_brumaveta`) con versionado SCD Tipo 2** en PostgreSQL 16 + `ontology.evidence_index` deduplicado + **6 primitivas semánticas genéricas** (sin spoilers) y un **benchmark justo de 3 vías** (`ontologia` vs. `text_to_sql_gold` vs. `text_to_sql_silver`) incluyendo batería **Holdout**.
>
> - **Para ejecutarlo, evaluar cualquier modelo/proveedor o hacerle preguntas a la ontología:** sigue **solo esta guía** (empieza por el Inicio Rápido).
> - **Para ver las corridas justas v2 ejecutadas** (con primitivas genéricas y acceso a capa Gold para el baseline sin ontología): revisa [../implementation/ejemplos-experimentos/](../implementation/ejemplos-experimentos/README.md).
> - **Para estudiar cómo se construyó la ontología paso a paso** (referencia histórica de desarrollo, *no necesaria para correr el experimento*): revisa [../implementation/bitacora/](../implementation/bitacora/README.md).

---

## Inicio Rápido (Recomendado para humanos y agentes de IA)

Si estás en Windows/PowerShell dentro de `app/`, **no necesitas orquestar los 15 comandos manualmente**. Usa los dos puntos de entrada deterministas:

### 1. Arrancar infraestructura, poblar datos y validar pruebas (`bootstrap.ps1`)

```powershell
Set-Location app

# Opción A · Stack base (Azurite + PostgreSQL + API + Worker)
.\scripts\bootstrap.ps1

# Opción B · Stack base + Langfuse v4 self-hosted (observabilidad y trazas limpias)
.\scripts\bootstrap.ps1 -WithLangfuse
```

*¿Qué hace `bootstrap.ps1` automáticamente?*
1. Verifica `python` (3.12+), `uv`, `podman` y `podman-compose` (y agrega rutas estándar de Windows al `PATH` / arranca `podman machine` si estaba detenida).
2. Crea `.env` desde `.env.example` si no existe (sin sobrescribir el tuyo) y corre `uv sync`.
3. Construye las 3 imágenes locales con `podman build` directo (evitando fallos de subrutas en Windows).
4. Levanta `postgres` y **espera con `pg_isready` hasta que acepte conexiones** antes de crear la base `langfuse` (eliminando la condición de carrera).
5. Levanta el stack (`--no-build`), espera `HTTP 200` en `/health` (`8000`) y Langfuse (`3000`), ejecuta `run-all`, corre la suite completa de `pytest` y finaliza con `cli doctor`.
6. *(Flags útiles: `-ResetLangfuse` limpia solo volúmenes/BD de Langfuse v3→v4 sin tocar datos del PoC; `-SkipBuild`, `-SkipPipeline`, `-SkipTests`, `-UseDocker`.)*

### 2. Verificar el entorno (`doctor`) y correr el experimento unificado (`run-experiment`)

```powershell
# Diagnóstico estructurado en JSON (Python, dataset, Postgres, Azurite, LLM, Langfuse v4)
uv run python -m ecommerce_ontology_worker.cli doctor --provider anthropic --model claude-haiku-5-5

# Experimento unificado de 3 vías (default: ontologia vs. text_to_sql_gold vs. text_to_sql_silver)
uv run python -m ecommerce_ontology_worker.cli run-experiment --suite holdout --modes ontologia,text_to_sql_gold,text_to_sql_silver --provider anthropic --model claude-haiku-5-5
uv run python -m ecommerce_ontology_worker.cli run-experiment --suite ambiguous --provider anthropic --model claude-haiku-5-5
```

El comando `run-experiment`:
- **Bloquea corridas accidentales en `mock`** (te pide especificar `--provider` real o `--allow-mock` explícitamente).
- Verifica credenciales en `.env`, extensión **Apache AGE**, validaciones del grafo y salud/autenticación de **Langfuse v4** *antes* de gastar tokens.
- Ejecuta la batería elegida (`--suite ambiguous`, `--suite holdout` con 7 preguntas nuevas de generalización, `--suite canonical`, o `--suite all`) en los modos indicados por `--modes`.
- Calcula métricas reales de **Prompt Caching** (`cache_read_tokens`, `cache_write_tokens`, `% hit` y ahorro en USD) y guarda automáticamente el **JSON crudo** y un **resumen Markdown** en `.cache/experiments/` (o en la ruta que indiques con `--out-dir`).

---

## Cómo hacer tus propias preguntas a la ontología

Una vez levantado el stack, puedes interactuar de tres formas:
1. **Interfaz Web + SSE:** abre `http://127.0.0.1:8000/` (por defecto consulta el estado **Vigente hoy**; ofrece selector discreto de auditoría temporal `as_of`, rol RBAC, proveedor y modo `ontologia`, `text_to_sql_gold` o `text_to_sql_silver`).
2. **Explorador visual del Grafo Ontológico (1 grafo único SCD Tipo 2 + Delta abiertas/cerradas + RBAC):** abre `http://127.0.0.1:8000/graph` (y el reporte justo 3 vías en `http://127.0.0.1:8000/report`).
3. **CLI puntual o REPL interactivo:**
   ```powershell
   # Consulta operativa por defecto (estado vigente hoy, is_current=true)
   uv run python -m ecommerce_ontology_worker.cli ask "¿Cómo le fue a mi negocio este mes y qué requiere atención hoy?" --role Finanzas --mode ontologia --provider anthropic --model claude-haiku-5-5
   # Auditoría temporal opcional sobre el mismo grafo único
   uv run python -m ecommerce_ontology_worker.cli ask "¿Cuál era la cobertura de V-001 antes del delta?" --role Compras --as-of 2026-11-23T14:00:00Z --mode ontologia --provider anthropic --model claude-haiku-5-5
   uv run python -m ecommerce_ontology_worker.cli repl
   ```

**¿Qué preguntas tienen sentido hacerle al dataset?**
- Puedes usar las **16 preguntas base + 8 casos de control** en [../demo/preguntas.md](../demo/preguntas.md), o las **9 preguntas ambiguas estilo fundador** de `run-experiment`.
- Para inventar tus propias preguntas (o pedirle a tu agente de IA que te sugiera preguntas nuevas con sentido), revisa qué fuentes y periodos existen en [../demo/README.md](../demo/README.md) y [../demo/INVENTARIO.md](../demo/INVENTARIO.md) (historia de Nov 2024 a Nov 2026 con cortes el `2026-11-23` a `14:00` y `18:30 UTC` sobre Shopify, Amazon US/MX, QuickBooks, Meta/Google Ads, 3PL, soporte, embudo CRO móvil y 7 PDFs).

---

## Consideraciones Críticas (Evita los 4 tropiezos más comunes)

1. **Riesgo de correr en modo `mock` por error:**
   - `.env.example` deja `LLM_PROVIDER=mock` a propósito para que `pytest` corra offline a `\$0 USD`.
   - Si quieres probar un LLM real, configura tu API key en `app/.env` (`ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `AZURE_FOUNDRY_*`, `VERTEX_PROJECT_ID` o `VERCEL_AI_GATEWAY_API_KEY`) y pasa `--provider <proveedor>` (o cambia `LLM_PROVIDER` en `.env`).
   - El comando `run-experiment` rechaza `mock` por defecto para evitar resultados falsos; usa `--allow-mock` solo si buscas un dry-run offline.
2. **Condición de carrera entre PostgreSQL y Langfuse (`CREATE DATABASE langfuse`):**
   - Si levantas los servicios manualmente, **no ejecutes `psql ... CREATE DATABASE langfuse;` inmediatamente después de arrancar `postgres`** sin comprobar `pg_isready`, porque Postgres tarda unos segundos en inicializar.
   - `scripts/bootstrap.ps1 -WithLangfuse` ya resuelve esto con espera activa (`pg_isready`) y creación idempotente de la base.
3. **Peculiaridades de Podman en Windows:**
   - Usa siempre **`podman-compose`** (con guion), **no** `podman compose` (con espacio).
   - Construye las 3 imágenes con `podman build` y levanta con `podman-compose ... up -d --no-build` (en Windows `podman-compose --build` puede fallar al resolver subrutas de `Dockerfile`).
   - Conserva los **volúmenes nombrados** (`azuritedata`, `pgdata`) en [compose.yaml](./compose.yaml): nunca los cambies a bind mounts de Windows para PostgreSQL.
   - Si `podman` no responde, ejecuta `podman machine start`. Si no está en `PATH`, agrega `$env:LOCALAPPDATA\Programs\Podman` y `$env:USERPROFILE\.local\bin`.
   - *(Alternativa: si usas Docker Desktop, pasa `-UseDocker` a `bootstrap.ps1` o usa `docker compose` con los mismos archivos YAML.)*
4. **Langfuse local es opcional (y v3 → v4 requiere volúmenes limpios):**
   - Los 5 contenedores de Langfuse (`web`, `worker`, `clickhouse`, `redis`, `minio`) son opcionales: el stack base del PoC (`azurite`, `postgres`, `api`, `worker`) funciona sin ellos.
   - Si tenías contenedores/volúmenes previos de Langfuse v3, ejecuta `.\scripts\bootstrap.ps1 -WithLangfuse -ResetLangfuse` para pasar en limpio a **Langfuse v4** sin perder tus datos del PoC.
   - Si prefieres cero contenedores locales de observabilidad, apunta `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY` y `LANGFUSE_SECRET_KEY` en `.env` a **Langfuse Cloud**.

---

## Qué persiste en Git vs. qué se crea en local

Al clonar el repositorio **ya tienes** el código Python (`packages/core`, `services/pipeline`, `services/worker`, `services/api`, `tests/`), los scripts (`scripts/bootstrap.ps1`), Compose (`compose.yaml`, `compose.langfuse.yaml`), el dataset fuente (`../demo/dataset/brumaveta-raw.zip`) y los resultados de experimentos v2 (`../implementation/ejemplos-experimentos/`).

Por diseño (`.gitignore`), se generan en local al correr `bootstrap.ps1`:
- `.env` (credenciales LLM y configuración local).
- `.venv/`, `.cache/` (Parquet Silver/Gold, DuckDB y reportes locales de `run-experiment`) y `.local_storage/`.
- Volúmenes nombrados de contenedores (`app_azuritedata`, `app_pgdata` y volúmenes de Langfuse v4).

---

## Referencia paso a paso manual (si prefieres ejecutar sin `bootstrap.ps1`)

### Paso 1 · Prerrequisitos y `.env`
1. Verifica `python --version` (3.12+), `uv --version`, `podman --version`, `podman-compose --version` y `podman ps`.
2. Valida integridad del dataset:
   ```powershell
   python -B ..\demo\herramientas\verify_dataset.py ..\demo\dataset\brumaveta-raw.zip
   ```
3. Instala dependencias y crea `.env`:
   ```powershell
   uv sync
   Copy-Item .env.example .env
   ```
4. Si levantarás Langfuse local, coloca en `.env`:
   ```env
   LANGFUSE_HOST=http://127.0.0.1:3000
   LANGFUSE_PUBLIC_KEY=pk-lf-ecom-ontology-brumaveta-local
   LANGFUSE_SECRET_KEY=sk-lf-ecom-ontology-brumaveta-local
   ```

### Paso 2 · Construir imágenes y levantar contenedores
```powershell
podman build -f services/pipeline/Dockerfile -t ecommerce-ontology-pipeline:local .
podman build -f services/api/Dockerfile -t ecommerce-ontology-api:local .
podman build -f services/worker/Dockerfile -t ecommerce-ontology-worker:local .

# Stack base solo:
podman-compose up -d --no-build

# O Stack base + Langfuse v4 (esperando a Postgres antes de crear la BD langfuse):
podman-compose up -d --no-build postgres azurite
podman exec ecommerce-ontology-postgres pg_isready -U ecommerce_ontology -d ecommerce_ontology
podman exec ecommerce-ontology-postgres psql -U ecommerce_ontology -d postgres -c "CREATE DATABASE langfuse;"
podman exec ecommerce-ontology-postgres psql -U ecommerce_ontology -d langfuse -c "CREATE EXTENSION IF NOT EXISTS age;"
podman-compose -f compose.yaml -f compose.langfuse.yaml up -d --no-build
```

### Paso 3 · Poblar datos, ontología y verificar pruebas
```powershell
uv run python -m ecommerce_ontology_pipeline.cli run-all
uv run pytest -v
uv run python -m ecommerce_ontology_worker.cli doctor
```
- Todas las pruebas (`48/48`) deben pasar en verde.
- Endpoints vivos:
  - Salud API: `http://127.0.0.1:8000/health`
  - Demo Web + SSE: `http://127.0.0.1:8000/`
  - Grafo Ontológico: `http://127.0.0.1:8000/graph`
  - Langfuse v4 UI (si se levantó): `http://127.0.0.1:3000` (`admin@ecommerce-ontology.local` / `EcomOntologyDev2026!`, proyecto `brumaveta-poc`).

---

## Solución rápida de problemas frecuentes

- **Límite de tokens (*circuit breaker*):** el default es `300,000` tokens (`AGENT_MAX_TOKENS=300000` en `.env`), ajustable con `--max-tokens <N>` (`0` desactiva el tope).
- **Langfuse muestra `\$0` en USD para un modelo nuevo (ej. `claude-haiku-5-5`):** el gasto exacto se calcula en `estimated_cost_usd` (JSON/Markdown y score de Langfuse) y en `operation.cost`; para verlo también en las gráficas nativas de Langfuse UI, registra el modelo en **Settings → Models** (`\$0.10` input / `\$0.50` output / `\$0.01` cache read por 1M).
- **`test_bloque_04_e2e.py` falla por API no lista:** confirma con `podman ps` que `ecommerce-ontology-api` y `ecommerce-ontology-worker` estén corriendo y que `http://127.0.0.1:8000/health` devuelva `200`.
