# Especificación Técnica de Implementación · PoC Ecommerce Ontology (Taller Brumaveta)

**Versión:** 1.0  
**Fecha:** 2026-12-07  
**Estado:** Activa — fuente de verdad para construir el PoC en local y migrarlo a Azure.

---

## 1. Propósito

Construir una **demo funcional, verificable y arquitectónicamente válida** del *Company Brain* de **Ecommerce Ontology** usando el dataset sintético de **Taller Brumaveta** ([brumaveta-raw.zip](../demo/dataset/brumaveta-raw.zip)), corriendo la infraestructura base en local con **Podman** y consumiendo modelos de IA en **Azure AI Foundry** (con respaldo configurable hacia Google Vertex AI o Vercel AI Gateway).

El objetivo es que toda la lógica (ingesta, saneamiento, modelos `dbt-duckdb`, ontología `Turtle/TriG + SHACL + PROV-O`, harness `Pydantic AI` y API `FastAPI`) nazca **desacoplada** para que, al aprobarse el presupuesto de **Azure Blob Storage**, **Azure PostgreSQL Flexible Server** y **Azure Container Apps**, el traspaso a la nube sea un cambio de variables de entorno y `push` de imágenes, sin reescribir lógica de negocio.

---

## 2. Decisiones arquitectónicas cerradas

Estas decisiones resuelven cualquier divergencia entre documentos históricos y son obligatorias para toda la implementación:

1. **Stack 100% Python:** Se elimina por completo Java / Spring Boot de este PoC. Pipeline, ontología, harness/worker y API de producto corren en **Python 3.12+** gestionado con **`uv`**.
2. **Contenedores locales con Podman (Windows):**
   - Toda la infraestructura emulada se define en `app/compose.yaml` (compatible con `podman compose` y `docker compose`).
   - **Regla crítica en Windows + Podman:** Usar siempre **volúmenes nombrados** (`pgdata`, `azuritedata`) para PostgreSQL y Azurite; **nunca** montar directorios de Windows (`./pgdata:/var/lib/postgresql/data`) dentro de Postgres para evitar errores de permisos con la VM Linux de Podman.
3. **Emulación 1:1 de almacenamiento Azure:** Se usa **Azurite** (`mcr.microsoft.com/azure-storage/azurite`) —no S3/MinIO— con cuatro contenedores Blob separados: `bronze`, `silver`, `gold` y `evidencia`. Además, `StoragePort` soportará modo carpeta local (`LOCAL_FS`) como respaldo para pruebas unitarias rápidas sin levantar contenedores.
4. **Motor analítico y base transaccional:**
   - **DuckDB + `dbt-duckdb`** embebido en Python leyendo/escribiendo **Parquet** particionado en Blob/Azurite (DuckDB no es un servidor separado).
   - **PostgreSQL 16** (en Podman) con esquemas lógicos separados: `catalog` (lotes, hashes, cursores, versiones publicadas), `ontology` (metadata de grafos y versiones) y `harness` (membresías/roles, cola persistente de trabajos, créditos, bitácora y propuestas).
5. **Framework del agente y proveedores de modelos:**
   - Se utiliza **Pydantic AI** para el `Data Analyst Agent` (en sustitución de una pila más pesada) manteniendo salidas tipadas (`RunResult`), herramientas con contratos Pydantic estrictos e inyección de contexto (`RunContext` con `store_id`, `role`, `cut_t`, `mode`).
   - **Model Routing por configuración (`.env`):**
     - **Proveedor principal:** **Azure AI Foundry** (`AzureProvider` con API Key en local o Entra ID / `azure-identity` en Azure).
     - **Proveedores alternos soportados sin cambiar el agente:** **Google Vertex AI** y **Vercel AI Gateway** (`VercelProvider`), más un proveedor `mock`/determinista para tests unitarios offline.
6. **API de producto:** **FastAPI** desacoplada del Worker mediante la cola persistente en PostgreSQL y contratos compartidos en `packages/core`.
7. **Observabilidad por fases:** En los Bloques 1 y 2 la trazabilidad vive en tablas de PostgreSQL + logs JSON estructurados (sin levantar Langfuse en Podman para no saturar RAM local). En el Bloque 4 se puede habilitar envío OpenTelemetry hacia Langfuse / Application Insights por variable de entorno.

---

## 3. Mapa de desacoplamiento Local ↔ Azure

| Capacidad | Local (Podman + Python) | Azure (Producción / Piloto) | Frontera de desacoplamiento |
| :--- | :--- | :--- | :--- |
| **Object Storage** | Contenedor **Azurite** (puerto `10000`) | **Azure Blob Storage (Hot LRS)** | Interfaz `StoragePort` (`read_raw(path) -> bytes`, `write_bytes`, `parquet_uri`) + `STORAGE_BACKEND` / `AZURE_STORAGE_CONNECTION_STRING` |
| **Base de control y cola** | Contenedor **`postgres:16-alpine`** (puerto `5432`) | **Azure Database for PostgreSQL Flexible Server** | `DATABASE_URL` + migraciones SQL versionadas |
| **Pipeline de datos y evals** | CLI / contenedor `pipeline-job` | **Azure Container Apps Jobs** | Mismo `Dockerfile` y comandos CLI idempotentes |
| **Worker de agentes (Harness)** | CLI / REPL (Bloque 2) y contenedor `agent-worker` (Bloque 4) | **Azure Container Apps** (Worker) | Consume únicamente Gold Parquet, TriG y evidencia saneada (solo lectura) |
| **API HTTP + Auth** | Contenedor `api` (**FastAPI**, puerto `8000`) | **Azure Container Apps** (FastAPI + **Entra ID**) | Interfaz `AuthProvider` (`SessionContext`: mock por headers en local ↔ JWT Entra ID en Azure) |
| **Modelos LLM** | **Azure AI Foundry** (o Vertex / Vercel) | **Microsoft Foundry** (con Managed Identity) | `ModelFactory` de Pydantic AI leyendo `LLM_PROVIDER` y `LLM_MODEL` desde `.env` |
| **Secretos** | Archivo `.env` local (ignorado por Git) | **Azure Key Vault** + Managed Identities | `pydantic-settings` leyendo variables de entorno |

---

## 4. Estructura objetivo del código (`app/`)

Todo el código ejecutable del PoC vivirá dentro de `app/` para mantener limpia la carpeta de documentación:

```text
app/
├── pyproject.toml                 # Workspace/dependencias gestionadas con uv
├── .env.example                   # Plantilla de variables (sin secretos reales)
├── compose.yaml                   # Azurite + Postgres 16 (y en Bloque 4: api, worker)
├── packages/
│   └── core/                      # Contratos Pydantic, settings, StoragePort, DB/migraciones, AuthPort
├── services/
│   ├── pipeline/                  # Plan 1: Bronze (verificación/ingesta), dbt-duckdb (Silver/Gold),
│   │   ├── Dockerfile             #         ontologia.ttl, restricciones.ttl, RDFLib + pySHACL + PROV-O
│   │   ├── dbt_project/
│   │   └── ontology/
│   ├── worker/                    # Plan 2: Harness Pydantic AI, ModelFactory (Foundry/Vertex/Vercel),
│   │   ├── Dockerfile             #         glosario EvoOntology, herramientas tipadas, EvaluationGate, REPL
│   │   └── glossary/
│   └── api/                       # Bloque 4: FastAPI (sesión/roles, cola Postgres, SSE/WebSocket,
│       ├── Dockerfile             #           página HTML mínima de demo y adaptador MCP opcional)
│       └── web/
└── tests/
    ├── test_bloque_01_pipeline.py
    ├── test_bloque_02_harness.py
    ├── test_bloque_03_casos.py
    └── test_bloque_04_e2e.py
```

---

## 5. Reglas no negociables de calidad y seguridad

1. **Aislamiento de `expected.json`:** `expected.json` **nunca** se sube al contenedor `bronze`, `silver`, `gold` ni `evidencia`, y jamás entra al corpus o contexto del agente. Solo lo leen `tests/` y `EvaluationGate`.
2. **Bitemporalidad estricta:** Toda tabla Silver/Gold y cada consulta respeta `effective_at` (cuándo ocurrió), `known_at` (cuándo lo supo la fuente) y `extracted_at` (cuándo llegó el lote). Al consultar un corte `T`, solo entran registros con `known_at <= T` y `extracted_at <= T`. Cargar el delta de las `18:30 UTC` **no puede alterar** los resultados del corte `14:00 UTC`.
3. **Aritmética exacta:** Importes monetarios en `Decimal` o centavos enteros (`_usd_cents`, `_minor`) con regla explícita de FX del día del evento; cero errores de punto flotante al centavo.
4. **Frontera Bronze → Silver (PII y cuarentena):** El agente y la API nunca tienen acceso a `bronze`. Solo consumen `gold`, grafos `TriG` publicados y `evidencia` saneada. Cualquier archivo faltante o con hash SHA-256 distinto bloquea el lote.
5. **Compuerta SHACL bloqueante:** Ningún grafo `TriG` se publica si falla `pySHACL` (ej. una `RevisionETA` con dos fechas vigentes o sin `prov:wasDerivedFrom`).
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

## 7. Protocolo de validación y cierre de bloque (Handoff)

Para garantizar continuidad entre sesiones, agentes o personas:

1. **Verificación de entrada (antes de programar):**
   - Leer `implementation/ESTADO.md`.
   - Si se va a iniciar el Bloque `N` (`N >= 2`), confirmar que existe `implementation/bitacora/bloque-0(N-1)-completado.md` con estado `APROBADO / COMPLETADO` y re-ejecutar el comando de tests del bloque `N-1`. Si algo falla, **detenerse y corregir** antes de abrir el bloque `N`.
2. **Verificación de salida (antes de declarar un bloque terminado):**
   - Ejecutar la suite de tests y comandos de aceptación del bloque `N` con evidencia real (sin omitir pruebas ni simular resultados).
   - Crear `implementation/bitacora/bloque-0N-completado.md` usando la plantilla de [bitacora/README.md](./bitacora/README.md).
   - Actualizar la tabla de [ESTADO.md](./ESTADO.md) cambiando el bloque `N` a `COMPLETADO`, enlazando su bitácora y marcando el bloque `N+1` como `LISTO PARA INICIAR`.
