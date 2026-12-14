# Especificación Técnica de Implementación · PoC Ecommerce Ontology (Taller Brumaveta)

**Versión:** 3.0  
**Fecha:** 2026-12-13  
**Estado:** Activa — fuente de verdad del PoC v3 (1 Grafo Apache AGE por Tenant + SCD Tipo 2 + `evidence_index` deduplicado + 6 primitivas genéricas + benchmark justo de 3 vías) en local y migración a Azure.

---

## 1. Propósito

Construir una **demo funcional, verificable y arquitectónicamente válida** del *Company Brain* de **Ecommerce Ontology** usando el dataset sintético de **Taller Brumaveta** ([brumaveta-raw.zip](../demo/dataset/brumaveta-raw.zip)), corriendo la infraestructura base en local con **Podman** y consumiendo modelos de IA configurables por `.env` (**Anthropic Direct**, **Azure AI Foundry**, **Google Gemini**, **Vertex AI** o **Vercel AI Gateway**).

El objetivo es que toda la lógica (ingesta, saneamiento, modelos `dbt-duckdb`, grafo ontológico en **PostgreSQL 16 + Apache AGE 1.5.0 (openCypher)** con validación bloqueante transaccional y `PROV-O`, harness `Pydantic AI` con **6 primitivas genéricas componibles** y API `FastAPI`) nazca **desacoplada** para que, al aprobarse el presupuesto de **Azure Blob Storage**, **Azure PostgreSQL Flexible Server (con extensión `age`)** y **Azure Container Apps**, el traspaso a la nube sea un cambio de variables de entorno y `push` de imágenes, sin reescribir lógica de negocio.

---

## 2. Decisiones arquitectónicas cerradas

Estas decisiones resuelven cualquier divergencia entre documentos históricos y son obligatorias para toda la implementación:

1. **Stack 100% Python:** Se elimina por completo Java / Spring Boot de este PoC. Pipeline, ontología, harness/worker y API de producto corren en **Python 3.12+** gestionado con **`uv`**.
2. **Contenedores locales con Podman (Windows):**
   - Toda la infraestructura emulada se define en `app/compose.yaml` (compatible con `podman compose` y `docker compose`).
   - **Regla crítica en Windows + Podman:** Usar siempre **volúmenes nombrados** (`pgdata`, `azuritedata`) para PostgreSQL y Azurite; **nunca** montar directorios de Windows (`./pgdata:/var/lib/postgresql/data`) dentro de Postgres para evitar errores de permisos con la VM Linux de Podman.
3. **Emulación 1:1 de almacenamiento Azure:** Se usa **Azurite** (`mcr.microsoft.com/azure-storage/azurite`) —no S3/MinIO— con cuatro contenedores Blob separados: `bronze`, `silver`, `gold` y `evidencia`. Además, `StoragePort` soportará modo carpeta local (`LOCAL_FS`) como respaldo para pruebas unitarias rápidas sin levantar contenedores.
4. **Motor analítico, motor de grafo y base transaccional (v2 · Bloque 5):**
   - **DuckDB + `dbt-duckdb`** embebido en Python leyendo/escribiendo **Parquet** particionado en Blob/Azurite (DuckDB no es un servidor separado).
   - **PostgreSQL 16 + Apache AGE 1.5.0 (`docker.io/apache/age:release_PG16_1.5.0`) + `pg_trgm`** (en Podman) como motor unificado transaccional, de grafos (**1 único grafo físico por empresa/tenant** `tenant_<store_id>`, ej. `tenant_taller_brumaveta`, con versionado **SCD Tipo 2** `valid_from`, `valid_to`, `known_at`, `is_current` vía `PostgresAgeGraphStore.apply_batch_scd2_in_tx`) y de búsqueda documental (`ontology.evidence_index` deduplicado por documento con `store_id`, vigencias e índices GIN FTS + trigram). Esquemas lógicos separados: `catalog` (lotes, hashes, cursores, versiones publicadas), `ontology` (versiones publicadas, `graph_validations`, `evidence_index`) y `harness` (membresías/roles, cola persistente de trabajos, créditos, bitácora y propuestas).
   - **Cero `rdflib`/`pyshacl` en runtime:** Los archivos `ontologia.ttl` y `restricciones.ttl` se conservan únicamente como referencia conceptual W3C. La validación bloqueante ocurre dentro de la misma transacción PostgreSQL (`graph_validator.py` con `ROLLBACK` automático ante violaciones).
5. **Framework del agente, 6 primitivas genéricas y benchmark justo de 3 vías:**
   - Se utiliza **Pydantic AI** para el `Data Analyst Agent` manteniendo salidas tipadas (`RunResult`), herramientas con contratos Pydantic estrictos e inyección de contexto (`RunContext` con `store_id`, `role`, `cut_t`, `mode`).
   - **Modo `ontologia` (cero acordeón):** opera exclusivamente con **6 primitivas semánticas genéricas componibles** (`inspect_semantic_catalog`, `query_gold_sql` con vistas DuckDB aisladas al corte `T`, `search_graph` y `traverse_graph` sobre Apache AGE con `1 <= max_hops <= 3`, `search_evidence`/`lookup_evidence` sobre `ontology.evidence_index` + `evidencia/` PROV-O, y `simulate_scenario` para Finanzas/Compras). Sin métricas *hardcoded* por caso.
   - **Modo `text_to_sql_gold` (baseline justo sin ontología):** tiene acceso a las **mismas tablas Gold + Silver autorizadas** y a un bloque de metadatos de esquema tipo Unity Catalog (`gold_metadata_prompt_block`), pero **sin** grafos Apache AGE, **sin** auto-aislamiento de corte ni índice documental `evidencia/`. La ontología opera estrictamente encima de la capa Gold.
   - **Modo `text_to_sql_silver` (baseline crudo):** SQL libre de solo lectura sobre Silver sin Gold, glosario ni grafos.
   - **Model Routing por configuración (`.env`):** **Anthropic Direct**, **Azure AI Foundry**, **Google Gemini**, **Google Vertex AI**, **Vercel AI Gateway** y proveedor `mock`/determinista para tests offline.
6. **API de producto:** **FastAPI** desacoplada del Worker mediante la cola persistente en PostgreSQL y contratos compartidos en `packages/core`.
7. **Observabilidad por fases:** En los Bloques 1 y 2 la trazabilidad vive en tablas de PostgreSQL + logs JSON estructurados (sin levantar Langfuse en Podman para no saturar RAM local). En el Bloque 4 se puede habilitar envío OpenTelemetry hacia Langfuse / Application Insights por variable de entorno.

---

## 3. Mapa de desacoplamiento Local ↔ Azure

| Capacidad | Local (Podman + Python) | Azure (Producción / Piloto) | Frontera de desacoplamiento |
| :--- | :--- | :--- | :--- |
| **Object Storage** | Contenedor **Azurite** (puerto `10000`) | **Azure Blob Storage (Hot LRS)** | Interfaz `StoragePort` (`read_raw(path) -> bytes`, `write_bytes`, `parquet_uri`) + `STORAGE_BACKEND` / `AZURE_STORAGE_CONNECTION_STRING` |
| **Base de control, grafo y cola** | Contenedor **`apache/age:release_PG16_1.5.0`** (puerto `5432`, PostgreSQL 16 + Apache AGE + `pg_trgm`) | **Azure Database for PostgreSQL Flexible Server** (con extensión `age` y `pg_trgm`) | `DATABASE_URL` + `GraphStorePort` (`PostgresAgeGraphStore`) + migraciones SQL versionadas |
| **Pipeline de datos y evals** | CLI / contenedor `pipeline-job` | **Azure Container Apps Jobs** | Mismo `Dockerfile` y comandos CLI idempotentes |
| **Worker de agentes (Harness)** | CLI / REPL y contenedor `agent-worker` | **Azure Container Apps** (Worker) | Consume únicamente Gold Parquet, grafos Apache AGE (openCypher) y evidencia saneada (solo lectura) |
| **API HTTP + Auth** | Contenedor `api` (**FastAPI**, puerto `8000`) | **Azure Container Apps** (FastAPI + **Entra ID**) | Interfaz `AuthProvider` (`SessionContext`: mock por headers en local ↔ JWT Entra ID en Azure) |
| **Modelos LLM** | **Azure AI Foundry** (o Vertex / Vercel) | **Microsoft Foundry** (con Managed Identity) | `ModelFactory` de Pydantic AI leyendo `LLM_PROVIDER` y `LLM_MODEL` desde `.env` |
| **Secretos** | Archivo `.env` local (ignorado por Git) | **Azure Key Vault** + Managed Identities | `pydantic-settings` leyendo variables de entorno |

---

## 4. Estructura objetivo del código (`app/`)

Todo el código ejecutable del PoC vivirá dentro de `app/` para mantener limpia la carpeta de documentación:

```text
app/
├── pyproject.toml                 # Workspace/dependencias gestionadas con uv (sin rdflib/pyshacl runtime)
├── .env.example                   # Plantilla de variables (sin secretos reales)
├── compose.yaml                   # Azurite + PostgreSQL 16 + Apache AGE 1.5.0 + api + worker
├── compose.langfuse.yaml          # Langfuse v4 self-hosted (opcional)
├── scripts/bootstrap.ps1          # Arranque determinista, run-all, pytest y doctor
├── packages/
│   └── core/                      # Contratos Pydantic, settings, StoragePort, DB, PostgresAgeGraphStore, AuthPort
├── services/
│   ├── pipeline/                  # Plan 1: Bronze (verificación/ingesta), dbt-duckdb (Silver/Gold),
│   │   ├── Dockerfile             #         CutGraphBuilder -> Apache AGE, graph_validator.py (ROLLBACK), PROV-O
│   │   ├── dbt_project/
│   │   └── ontology/              #         ontologia.ttl y restricciones.ttl (referencia conceptual W3C)
│   ├── worker/                    # Plan 2: Harness Pydantic AI, ModelFactory, 6 primitivas genéricas,
│   │   ├── Dockerfile             #         semantic_catalog.json, benchmark 3 vías + Holdout, REPL
│   │   └── glossary/
│   └── api/                       # Bloque 4/5: FastAPI (sesión/roles, cola Postgres, SSE,
│       ├── Dockerfile             #             demo web, explorador /graph sobre Apache AGE)
│       └── web/
└── tests/
    ├── test_bloque_01_pipeline.py
    ├── test_bloque_02_harness.py
    ├── test_bloque_03a_casos.py
    ├── test_bloque_03b_casos.py
    ├── test_bloque_04_e2e.py
    ├── test_bloque_05_age_primitives.py
    ├── test_bloque_06_single_graph_scd2.py
    └── test_experiment_runner.py
```

---

## 5. Reglas no negociables de calidad y seguridad

1. **Aislamiento de `expected.json`:** `expected.json` **nunca** se sube al contenedor `bronze`, `silver`, `gold` ni `evidencia`, y jamás entra al corpus o contexto del agente. Solo lo leen `tests/` y `EvaluationGate`.
2. **Bitemporalidad estricta:** Toda tabla Silver/Gold y cada consulta respeta `effective_at` (cuándo ocurrió), `known_at` (cuándo lo supo la fuente) y `extracted_at` (cuándo llegó el lote). Al consultar un corte `T`, solo entran registros con `known_at <= T` y `extracted_at <= T`. Cargar el delta de las `18:30 UTC` **no puede alterar** los resultados del corte `14:00 UTC`.
3. **Aritmética exacta:** Importes monetarios en `Decimal` o centavos enteros (`_usd_cents`, `_minor`) con regla explícita de FX del día del evento; cero errores de punto flotante al centavo.
4. **Frontera Bronze → Silver (PII y cuarentena):** El agente y la API nunca tienen acceso a `bronze`. Solo consumen `gold`, grafos publicados en **PostgreSQL + Apache AGE** y `evidencia` saneada. Cualquier archivo faltante o con hash SHA-256 distinto bloquea el lote.
5. **Compuerta de validación transaccional bloqueante (v3 · SCD Tipo 2):** Ningún lote sobre el grafo único por tenant (`tenant_taller_brumaveta`) se publica si falla `graph_validator.py` (ej. duplicación SCD2, una `OrdenCompra` sin exactamente 1 `RevisionETA` vigente al `batch_as_of`, nodos sin `WAS_DERIVED_FROM`, fuga temporal `known_at > batch_as_of` o evidencia huérfana); el fallo ejecuta `ROLLBACK` atómico únicamente del lote corrupto dejando intacto el estado previo del grafo único y audita el bloqueo en `ontology.graph_validations`.
6. **Control de acceso por rol:** Cuatro roles estrictos (`Finanzas`, `Compras`, `Marketing`, `Soporte`) verificados **antes** de ejecutar cualquier herramienta. Los intentos denegados se registran en bitácora y no filtran datos.
7. **Sin alucinación de datos ausentes:** Si falta una tasa FX, el ritmo de despachos es `0` (`«sin ritmo observable»`) o el rol no tiene permiso, el sistema responde explícitamente `pendiente` o `denegado`.

---

## 6. Plan de implementación por bloques y compuertas de validación

> **Regla de avance:** Ningún bloque puede iniciarse si el bloque anterior no tiene su reporte en `bitacora/bloque-0X-completado.md` y sus tests pasando en verde.

### Bloque 0 · Prerrequisitos del entorno local (Setup previo)
* **Objetivo:** Garantizar que la máquina de desarrollo tiene Python, `uv`, dataset válido y **Podman** operativo con Compose.
* **Criterio de aceptación (Gate 0):**
  - `python --version` >= 3.11 y `uv --version` operativos.
  - `python -B demo/herramientas/verify_dataset.py demo/dataset/brumaveta-raw.zip` devuelve `"status": "valid"`.
  - `podman machine list` muestra una máquina en estado `Currently running` y `podman ps` responde sin error.
  - `podman compose version` o `podman-compose --version` responde correctamente.

---

### Bloque 1 · Infraestructura local + Pipeline y Ontología del Caso 1 (`V-001`)
* **Referencias:** [steps.md](../docs/steps.md), [caso-01-v001-compras.md](../docs/casos/caso-01-v001-compras.md), [plan-company-brain.html](../plan-company-brain.html).
* **Alcance a construir:**
  1. `app/pyproject.toml` (con `uv`), `.env.example`, `compose.yaml` (Azurite + PostgreSQL 16 con volúmenes nombrados) y migraciones SQL iniciales en `packages/core`.
  2. `packages/core`: `Settings` (`pydantic-settings`), contratos base y `StoragePort` (`read_raw(path) -> bytes`, escritura/lectura de Parquet y evidencia) con adaptadores `AzuriteBlobStorage` y `LocalFsStorage`.
  3. `services/pipeline`:
     - **Bronze:** Verifica `brumaveta-raw.zip` (SHA-256, tamaño, conteo) y carga `raw/` + `manifest.json` en el contenedor `bronze` de Azurite (excluyendo `expected.json`), registrando lote y manifiesto en PostgreSQL.
     - **Staging / Silver / Gold (`DuckDB` + `dbt-duckdb`):** Implementa los insumos de Compras para `V-001` (`variant_mapping`, `routes`, `remote_fulfillment_eligibility`, `fba_inventory_daily`, `inventory_movements`, `fba_customer_shipments`, `promotions`, `purchase_orders`, `supplier_eta_update.pdf`, `email_supplier_v001_batch_terms.md`). Publica Parquet en `silver`/`gold` y vistas parametrizadas `gold_stock_vendible(T)`, `gold_cobertura_dias(T)` y `gold_reposicion_abierta(T)`.
     - **Ontología v1 y evidencia (`RDFLib` + `pySHACL` + `PROV-O`):** Genera `ontologia.ttl`, `restricciones.ttl`, copia evidencia saneada en `evidencia` y publica grafos nombrados `bv:corte-20261123T1400Z` y `bv:corte-20261123T1830Z` en `TriG`, registrando versiones publicadas y localizadores en PostgreSQL.
     - `services/pipeline/Dockerfile` listo para construir la imagen del job.
* **Criterios de aceptación (Gate 1 — `pytest tests/test_bloque_01_pipeline.py`):**
  1. Carga en Azurite + registro en PostgreSQL ejecutados y verificados (cero archivos de `expected.json` en Azurite).
  2. **Corte `2026-11-23T14:00:00Z`:** `V-001` en `FBA-US` = **`139`** vendibles (`141 - 2`), ritmo `47 / 7`, cobertura **`20.70`** días, ETA `PO-DEMO-20261116` = **`2026-11-27T10:00:00Z`**. El aviso `supplier_eta_update.pdf` y `email_supplier_v001_batch_terms.md` **no aparecen**.
  3. **Corte `2026-11-23T18:30:00Z`:** `V-001` en `FBA-US` = **`137`** vendibles (`141 - 4`), cobertura **`20.40`** días, ETA = **`2026-12-03T10:00:00Z`** con cita `PROV-O` a la fila 2 del CSV delta, página 1 de `supplier_eta_update.pdf` y `email_supplier_v001_batch_terms.md`.
  4. **Inmutabilidad e idempotencia:** Re-ejecutar el delta mantiene los mismos conteos y no altera las cifras ni citas del corte `14:00 UTC`.
  5. **Validación negativa:** Una revisión sin `prov:wasDerivedFrom` o con dos fechas `llegadaPrevista` **falla `pySHACL`** y bloquea la publicación.
  6. **Consistencia SQL ↔ SPARQL:** La consulta SPARQL sobre ambos grafos devuelve exactamente las mismas fechas de llegada que DuckDB.
* **Entregable de cierre:** `implementation/bitacora/bloque-01-completado.md` + actualización de `ESTADO.md`.

---

### Bloque 2 · Harness desacoplado (`Pydantic AI`) + `EvaluationGate` + REPL (Caso 1)
* **Referencias:** [harness.md](../docs/harness.md), [caso-01-v001-compras.md](../docs/casos/caso-01-v001-compras.md).
* **Alcance a construir:**
  1. `services/worker`:
     - **Compuerta de acceso y presupuesto:** Exige `store_id`, `role`, `cut_t`, `mode` (`text_to_sql` | `ontologia`) y topes de pasos/tiempo/tokens antes de tocar datos. Registra cada ejecución y cada denegación en PostgreSQL (`harness.*`).
     - **`ModelFactory` multi-proveedor (Pydantic AI):** Soporte configurable por `.env` para **Azure AI Foundry** (`AzureProvider`), **Google Vertex AI**, **Vercel AI Gateway** (`VercelProvider`) y un modo `mock` para pruebas unitarias sin costo.
     - **Glosario *EvoOntology* v1:** Mapeo versionado (`stock_vendible`, `ritmo_7d`, `cobertura_dias`, `revision_eta_vigente`, `promocion_expuesta`).
     - **Herramientas tipadas (`Pydantic`):** `query_gold_metric` (DuckDB sobre Parquet Gold), `query_rdf_graph` (SPARQL sobre TriG del corte `T`), `lookup_evidence` (lector `PROV-O` puntual por fila/línea/página saneada) y `simulate_scenario` (proyecciones explícitas). Para modo `text_to_sql` de control: `sql_readonly_query` sobre Silver sin glosario ni grafo.
     - **Salida estructurada (`RunResult`):** cifras exactas, unidad/moneda, corte, frescura, supuestos, citas `PROV-O` y decisión pendiente.
     - **Runner CLI (`EvaluationGate`):** Ejecuta la comparativa A/B `text_to_sql` vs. `ontologia` sobre el Caso 1 contra `expected.json` y genera reporte en tabla/JSON.
     - **REPL interactivo en terminal (`rich`):** Permite elegir rol, corte, modo y modelo para probar preguntas en vivo.
* **Criterios de aceptación (Gate 2 — `pytest tests/test_bloque_02_harness.py` + corrida CLI):**
  1. En modo `ontologia`, el agente reproduce las cifras y citas exactas del Caso 1 en ambos cortes (14:00 y 18:30 UTC) y nunca filtra el aviso de las 16:00 al corte de las 14:00.
  2. El `EvaluationGate` corre en modo dual (`text_to_sql` vs. `ontologia`) y emite métricas de exactitud, fugas de corte, citas verificables, latencia y tokens.
  3. Un rol no autorizado o intento de leer `bronze` / `expected.json` es rechazado y queda registrado en PostgreSQL.
  4. `ModelFactory` cambia de proveedor (`azure_foundry` / `vertex` / `vercel` / `mock`) únicamente por variables de entorno, verificado por tests.
* **Entregable de cierre:** `implementation/bitacora/bloque-02-completado.md` + actualización de `ESTADO.md`.

---

### Bloque 3 · Ampliación de Casos 2 al 9 (Cobertura total de Brumaveta)
* **Referencias:** [casos/README.md](../docs/casos/README.md) y `caso-02` a `caso-09`, [preguntas.md](../demo/preguntas.md).
* **Nota de ejecución:** Al estar ya desacoplados `pipeline`, `ontology` y `worker`, este bloque se divide en **3A** y **3B** (y opcionalmente puede acelerarse con `/swarm` en Antigravity).

#### Bloque 3A · Casos 2 al 5 (Shopify bitemporal, Buen Fin MX, Caja QuickBooks, Facturas `PO-00663`)
* **Alcance:** Extender Silver/Gold (`dbt-duckdb`), `ontologia.ttl` / `restricciones.ttl`, glosario y `EvaluationGate` para:
  - **Caso 2:** Reembolso tardío Shopify `81000004668` (pedido `61000044156`) solo visible a las 18:30; corte 14:00 intacto.
  - **Caso 3:** Buen Fin México 2025 (**USD 22,971.34**) vs. 2026 (**USD 19,214.54**), FX diario, recargo agregado **USD 1,824** sin prorratear + correo 3PL.
  - **Caso 4:** Caja y vencimiento (`BILL-01608` vence 25 nov vs. liquidación estimada `amazon-mx` 27 nov); bloqueo a roles `Marketing` y `Soporte`.
  - **Caso 5:** `PO-00663` (`R-00706` y `R-00712`, dos facturas de **USD 937.20** no deduplicadas; saldo de `BILL-00712` pasa de `937.20` a `0`).
* **Gate 3A:** `pytest tests/test_bloque_03a_casos.py` pasa al 100% contra `expected.json` y `pySHACL` valida todos los grafos.
* **Entregable de cierre:** `implementation/bitacora/bloque-03a-completado.md` + actualización de `ESTADO.md`.

#### Bloque 3B · Casos 6 al 9 (Meta/Devoluciones/Soporte, `V-076` envejecido, Auditoría 3PL, CRO móvil)
* **Alcance:** Extender Silver/Gold, ontología, glosario, simulador y `EvaluationGate` para:
  - **Caso 6:** `META-2026-11` (**USD 3,371.14**), fletes de retorno `USD 7.35` (`RET-81000004668` esperado vs. `RET-81000004472` revisión de excepción), políticas y lente de solo lectura para rol **`Soporte`** (bloqueando COGS/margen/QuickBooks).
  - **Caso 7:** `V-076` stock envejecido + `ScenarioSimulator` respetando piso `24 %` en `promotion_policy.md` y marcando proyecciones explícitas.
  - **Caso 8:** Auditoría 3PL (`3pl_rate_card`) detectando **64 líneas disputables / USD 258.60** (`58` sobrepeso = `USD 243.60` con peso máx. `167 g <= 300 g` + `6` cancelados = `USD 15.00`); bloqueo a `Marketing` y `Soporte`.
  - **Caso 9:** Embudo móvil `SHOP-US` (`P-01` **3.35%** Ficha → Carrito en móvil vs. **11.00%** escritorio y **8.55%** pares móvil), `97` devoluciones `size_fit` y complemento poscompra `V-001 -> V-005` (`175` pedidos).
* **Gate 3B:** `pytest tests/test_bloque_03b_casos.py` + corrida completa de `EvaluationGate` sobre los 8 casos de control y las 16 preguntas de `preguntas.md`.
* **Entregable de cierre:** `implementation/bitacora/bloque-03b-completado.md` + actualización de `ESTADO.md`.

---

### Bloque 4 · API `FastAPI` + Worker en Cola + Demo Funcional en Contenedores Podman
* **Referencias:** [arquitectura-harness-azure.svg](../arquitectura-azure/arquitectura-harness-azure.svg), [harness.md](../docs/harness.md) (Fases 2 y 3).
* **Alcance a construir:**
  1. `services/api` (**FastAPI**):
     - Autenticación por interfaz `AuthProvider` (selector/header de sesión en local, preparado para JWT de **Entra ID**).
     - Endpoints: crear consulta (reserva créditos y encola en PostgreSQL), consultar estado/stream **SSE**, listar cortes/versiones publicadas, abrir evidencia saneada por referencia opaca `PROV-O` (revalidando permisos) y registrar propuestas/aprobaciones.
  2. `services/worker` en modo demonio/cola:
     - Reclama solicitudes pendientes de PostgreSQL con clave idempotente, ejecuta el agente `Pydantic AI`, persiste resultado, citas y consumo de tokens/costo.
  3. Contenedores completos en `compose.yaml`: `azurite`, `postgres`, `pipeline-job` (perfil bajo demanda), `api` y `worker`, listos para levantar con `podman compose up -d`.
  4. **Interfaz de demostración:** Página HTML ligera servida por FastAPI con selector de `rol`, `corte (14:00 / 18:30)`, `modo (ontologia / text_to_sql)` y `proveedor/modelo`, mostrando streaming de herramientas usadas, cifras, citas `PROV-O` clickeables y estado de permisos. *(Opcional en este bloque: adaptador MCP sobre el mismo arnés).*
* **Criterios de aceptación (Gate 4 — `pytest tests/test_bloque_04_e2e.py` + demo en vivo):**
  1. `podman compose up -d` levanta `azurite`, `postgres`, `api` y `worker` sanos.
  2. Flujo E2E completo desde HTTP/UI: consulta de Compras en ambos cortes, consulta de Finanzas (Buen Fin / 3PL), consulta de Soporte permitida y denegación auditada de Soporte/Marketing intentando leer COGS/QuickBooks.
  3. Cero secretos hardcodeados; checklist de migración a Azure (variables de entorno y `podman build` de las 3 imágenes) verificado.
* **Entregable de cierre:** `implementation/bitacora/bloque-04-completado.md` + actualización final de `ESTADO.md`.

---

### Bloque 5 (v2) · Evolución a PostgreSQL + Apache AGE + 6 Primitivas Genéricas + Benchmark Justo 3 Vías
* **Referencias:** [bloque-05-v2-age-primitivas-completado.md](./bitacora/bloque-05-v2-age-primitivas-completado.md).
* **Motivación:** Eliminar dependencias runtime de `rdflib`/`pyshacl`/archivos `.trig` moviendo el grafo ontológico y la búsqueda documental directamente a **PostgreSQL 16 + Apache AGE 1.5.0**, retirar las herramientas/métricas *hardcoded* del agente v1 y nivelar el campo de evaluación dando al baseline sin ontología (`text_to_sql_gold`) acceso completo a la capa semántica Gold + metadatos de esquema (sin grafos ni `evidencia/`).
* **Alcance implementado:**
  1. **Infraestructura y almacenamiento de grafos (`GraphStorePort` / `PostgresAgeGraphStore`):** `docker.io/apache/age:release_PG16_1.5.0`, extensión `age` + `pg_trgm`, grafos por corte `brumaveta_corte_20261123t1400z` y `brumaveta_corte_20261123t1830z`, índice documental `ontology.evidence_index` (GIN FTS + trigram) y `/api/ontology/graph` leyendo directamente de Apache AGE.
  2. **Validación bloqueante transaccional (`graph_validator.py`):** Reglas declarativas en SQL/openCypher dentro de la misma transacción `BEGIN ... COMMIT/ROLLBACK`, auditadas en `ontology.graph_validations`.
  3. **6 Primitivas Genéricas (`tools.py`, `agent.py`, `semantic_catalog.json`):** `inspect_semantic_catalog`, `query_gold_sql` (aislado estrictamente a `cut_t` y rol), `search_graph`, `traverse_graph` (`1 <= max_hops <= 3`), `search_evidence`/`lookup_evidence`, y `simulate_scenario` (Finanzas/Compras). Retirados `handlers_3a.py`, `handlers_3b.py`, `GoldMetricName` y `RdfQueryName`.
  4. **Benchmark justo de 3 vías + Holdout (`ambiguous_eval.py`, `experiment_runner.py`):** Modos `ontologia`, `text_to_sql_gold` (capa semántica Gold sin grafos) y `text_to_sql_silver`, más batería `HOLDOUT_UNSEEN_SUITE` (7 casos nuevos de generalización, multi-dominio, bitemporalidad documental, linaje multi-salto, trampa no observable y RBAC indirecto).
* **Gate 5 (`pytest tests/test_bloque_05_age_primitives.py` + regresión completa `38/38`):**
  1. `query_gold_sql` bloquea fugas entre cortes incluso con `WHERE cut_t` explícito y aplica RBAC estricto.
  2. `traverse_graph` rechaza `max_hops > 3` / `< 1`, resuelve linaje multi-salto en Apache AGE y bloquea nodos financieros para `Soporte`.
  3. `build_and_publish_ontology` hace `ROLLBACK` ante nodos huérfanos sin alterar el grafo válido publicado previamente.
  4. `text_to_sql_gold` consulta Gold + Silver sin filtro automático de corte y sin acceso a grafos/documentos; cero imports runtime de `rdflib`/`pyshacl`.
* **Entregable de cierre:** `implementation/bitacora/bloque-05-v2-age-primitivas-completado.md` + actualización de `ESTADO.md`.

---

### Bloque 6 (v3) · Arquitectura Empresarial: 1 Grafo por Tenant + SCD Tipo 2 + UX Operativa («Hoy» por defecto)
* **Referencias:** [bloque-06-v3-single-graph-scd2-completado.md](./bitacora/bloque-06-v3-single-graph-scd2-completado.md).
* **Motivación:** Eliminar los grafos por corte (`brumaveta_corte_*`), las reconstrucciones destructivas `DROP + CREATE`, la duplicación de evidencias estables y la obligación de elegir corte en cada consulta, logrando que la topología física del PoC sea idéntica a producción en Azure.
* **Alcance implementado:**
  1. **1 grafo Apache AGE por empresa (`tenant_taller_brumaveta`) + SCD Tipo 2 (`graph_store.py`, `ontology.py`, `ontology_cases_3a.py`, `ontology_cases_3b.py`):** `apply_batch_scd2_in_tx` mantiene 0 duplicación en nodos estables (`273` reutilizados en `18:30`), cierra versiones mutables (`valid_to`, `is_current=false`) y abre solo deltas nuevos.
  2. **`ontology.evidence_index` deduplicado (`db.py`, `tools.py`):** 1 registro único por documento (sin sufijos `-corte-`) filtrado por `store_id` y `known_at <= as_of AND extracted_at <= as_of` (o `is_current=TRUE`).
  3. **Validación bloqueante SCD Tipo 2 (`graph_validator.py`):** Verifica el slice activo al `batch_as_of` en el grafo único y hace `ROLLBACK` por lote ante fallos.
  4. **Capa Gold y experiencia operativa (`gold_stock_envejecido_cuts.sql`, `main.py`, `graph_view.py`, `index.html`, `graph.html`, `cli.py`):** `as_of`/`cut_t` opcional (por defecto estado vigente `is_current=true`), vista `Delta SCD2` en `/graph` mostrando versiones abiertas y cerradas, y columna `observed_unit_price_usd_cents` en Gold.
* **Gate 6 (`pytest tests/test_bloque_06_single_graph_scd2.py` + regresión completa `44/44`):**
  1. Exactamente 1 grafo AGE (`tenant_taller_brumaveta`) tras 2 y 3 lotes incrementales y 0 duplicación en entidades estables/evidencias.
  2. Cero fugas temporales al consultar `as_of = 14:00` sobre el mismo grafo único que contiene `18:30`.
  3. `ROLLBACK` atómico ante un lote corrupto sin alterar el estado vigente del grafo único.
  4. Re-ejecución del benchmark justo 3 vías (`claude-haiku-5-5`, 48 corridas en Langfuse v4 limpio): **`ontologia` `15/16` (93.8%, Holdout `7/7`, Ambiguous `8/9`, `16/16` sin fuga)** vs. `text_to_sql_gold` `11/16` (68.8%) y `text_to_sql_silver` `3/16` (18.8%).
* **Entregable de cierre:** `implementation/bitacora/bloque-06-v3-single-graph-scd2-completado.md` + actualización de `ESTADO.md`.

---

## 7. Protocolo de validación y cierre de bloque (Handoff)

Para garantizar continuidad entre sesiones, agentes o personas:

1. **Verificación de entrada (antes de programar):**
   - Leer `implementation/ESTADO.md`.
   - Si se va a iniciar el Bloque `N` (`N >= 2`), confirmar que existe `implementation/bitacora/bloque-0(N-1)-completado.md` con estado `APROBADO / COMPLETADO` y re-ejecutar el comando de tests del bloque `N-1`. Si algo falla, **detenerse y corregir** antes de abrir el bloque `N`.
2. **Verificación de salida (antes de declarar un bloque terminado):**
   - Ejecutar la suite de tests y comandos de aceptación del bloque `N` con evidencia real (sin omitir pruebas ni simular resultados).
   - Crear `implementation/bitacora/bloque-0N-completado.md` usando la plantilla de [bitacora/README.md](./bitacora/README.md).
   - Actualizar la tabla de [ESTADO.md](./ESTADO.md) cambiando el bloque `N` a `COMPLETADO`, enlazando su bitácora y marcando el bloque `N+1` como `LISTO PARA INICIAR`.
