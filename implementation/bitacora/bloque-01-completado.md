# Cierre del Bloque 1 · Infraestructura local + Pipeline y Ontología del Caso 1 (`V-001`)

- **Fecha:** 2026-12-07
- **Responsable / Agente:** Antigravity (ejecución autónoma `/goal` con skill `poc-brumaveta`)
- **Estado:** COMPLETADO
- **Validación del bloque anterior:** Gate 0 re-verificado en verde (`verify_dataset.py` → `"status": "valid"`, `1,641` archivos, `657,784` registros; `podman 6.2.0`, `podman-compose 1.6.0`, `podman info` → `linux amd64 6.2.1`).

## 1. Resumen de lo implementado
- **Infraestructura local en Podman (`app/compose.yaml`):**
  - Contenedores `ecommerce-ontology-azurite` (`mcr.microsoft.com/azure-storage/azurite:3.33.0`, puerto `10000`, con `--skipApiVersionCheck`) y `ecommerce-ontology-postgres` (`docker.io/library/postgres:16-alpine`, puerto `5432`) utilizando **volúmenes nombrados** (`azuritedata`, `pgdata`).
- **Núcleo compartido (`packages/core/ecommerce_ontology_core`):**
  - `settings.py` (`pydantic-settings`), `models.py` (contratos Pydantic y utilidades bitemporales), `storage.py` (`StoragePort` con adaptadores `AzuriteBlobStorage` y `LocalFsStorage`, 4 contenedores `bronze`/`silver`/`gold`/`evidencia` y bloqueo estricto contra `expected.json`), `db.py` (migraciones versionadas en PostgreSQL para esquemas `catalog`, `ontology` y `harness`) y `auth.py` (`AuthPort` + `LocalHeaderAuthProvider` / contrato `EntraIdAuthProvider`).
- **Pipeline de datos y ontología (`services/pipeline`):**
  - `bronze.py`: verificación SHA-256, tamaño y conteo de filas de los `1,641` archivos de `brumaveta-raw.zip`, carga idempotente a Azurite `bronze` excluyendo `expected.json`, y registro en `catalog.batches` / `catalog.manifest_files`.
  - `silver.py`: normalización bitemporal a Parquet en `silver` (`catalog_variant_mapping`, `operations_routes`, `amazon_remote_fulfillment_eligibility`, `amazon_fba_inventory_daily`, `fulfillment_inventory_movements`, `amazon_fba_customer_shipments`, `operations_promotions`, `operations_purchase_orders`, `operations_documents`) y copia de evidencia saneada (incluyendo índice de páginas PDF) en contenedor `evidencia`.
  - `dbt_project/` + `gold.py`: proyecto real `dbt-duckdb` (`stg_*` + `gold_stock_vendible_cuts`, `gold_cobertura_dias_cuts`, `gold_reposicion_abierta_cuts`, `gold_promociones_expuestas_cuts`), macros parametrizadas `gold_stock_vendible(T)`, `gold_cobertura_dias(T)` y `gold_reposicion_abierta(T)` en DuckDB, exportación Parquet a `gold` y registro en `catalog.published_datasets`.
  - `ontology/ontologia.ttl`, `ontology/restricciones.ttl` y `ontology.py`: vocabulario OWL/RDFS v1, validación bloqueante `pySHACL`, grafos nombrados `bv:corte-20261123T1400Z` y `bv:corte-20261123T1830Z` en `TriG` con enlaces `PROV-O` (`prov:wasDerivedFrom`), y registro en `ontology.graph_versions`, `ontology.evidence_index` y `ontology.shacl_validations`.
  - `services/pipeline/Dockerfile` listo para empaquetar el job.

## 2. Archivos creados o modificados
- `app/pyproject.toml`, `.env.example`, `.gitignore`, `compose.yaml`
- `app/packages/core/ecommerce_ontology_core/{__init__.py,settings.py,models.py,storage.py,db.py,auth.py}`
- `app/services/pipeline/ecommerce_ontology_pipeline/{__init__.py,bronze.py,silver.py,gold.py,ontology.py,cli.py}`
- `app/services/pipeline/dbt_project/{dbt_project.yml,profiles.yml,models/staging/*.sql,models/gold/*.sql}`
- `app/services/pipeline/ontology/{ontologia.ttl,restricciones.ttl}`
- `app/services/pipeline/Dockerfile`
- `app/tests/test_bloque_01_pipeline.py`

## 3. Evidencia de pruebas y compuerta de aceptación (Gate 1)

```text
$ podman ps
CONTAINER ID  IMAGE                                           COMMAND               CREATED        STATUS                   PORTS                                                           NAMES
74c5cb6e725b  mcr.microsoft.com/azure-storage/azurite:3.33.0  azurite-blob --bl...  6 seconds ago  Up 4 seconds (starting)  0.0.0.0:10000->10000/tcp, :::10000->10000/tcp, 10001-10002/tcp  ecommerce-ontology-azurite
2a4faa939124  docker.io/library/postgres:16-alpine            postgres              5 seconds ago  Up 3 seconds (starting)  0.0.0.0:5432->5432/tcp, :::5432->5432/tcp                       ecommerce-ontology-postgres

$ cd app && uv run pytest tests/test_bloque_01_pipeline.py -v
tests/test_bloque_01_pipeline.py::test_01_bronze_azurite_and_postgres_no_expected_json PASSED [ 16%]
tests/test_bloque_01_pipeline.py::test_02_cut_1400_v001_metrics_and_no_future_leak PASSED [ 33%]
tests/test_bloque_01_pipeline.py::test_03_cut_1830_v001_metrics_and_provo_citations PASSED [ 50%]
tests/test_bloque_01_pipeline.py::test_04_immutability_and_idempotency PASSED [ 66%]
tests/test_bloque_01_pipeline.py::test_05_negative_shacl_blocks_invalid_revisions PASSED [ 83%]
tests/test_bloque_01_pipeline.py::test_06_sql_sparql_consistency_and_zero_rate_guard PASSED [100%]
======================= 6 passed, 15 warnings in 43.87s =======================
```

## 4. Checklist de criterios de aceptación de SPEC.md
- [x] Carga en Azurite + registro en PostgreSQL ejecutados y verificados (cero archivos `expected.json` en Azurite y rechazo activo en `StoragePort`).
- [x] Corte `2026-11-23T14:00:00Z`: `V-001` en `FBA-US` = `139` vendibles (`141 - 2`), ritmo `47 / 7` (`21` US + `26` MX), cobertura `20.70` días, ETA `PO-DEMO-20261116` = `2026-11-27T10:00:00Z`; sin `supplier_eta_update.pdf` ni `email_supplier_v001_batch_terms.md`.
- [x] Corte `2026-11-23T18:30:00Z`: `V-001` en `FBA-US` = `137` vendibles (`141 - 4`), cobertura `20.40` días, ETA = `2026-12-03T10:00:00Z` con citas `PROV-O` a fila 2 del CSV delta, página 1 de `supplier_eta_update.pdf` y `email_supplier_v001_batch_terms.md`.
- [x] Inmutabilidad e idempotencia verificadas tras re-ejecución completa del pipeline.
- [x] Validación negativa `pySHACL`: revisión sin `prov:wasDerivedFrom` o con dos fechas `llegadaPrevista` rechazada y bloqueada.
- [x] Consistencia SQL ↔ SPARQL exacta en ambos cortes y guarda `'sin ritmo observable'` cuando `shipments_7d_total = 0`.

## 5. Desviaciones, notas técnicas o pendientes para el siguiente bloque
- **Nota WSL2 + Podman 6.2.1:** En kernel `6.6.87.2-microsoft-standard-WSL2`, `netavark` falló aplicando reglas `nftables` en la red bridge por defecto; se configuró `[network] firewall_driver = "none"` en `/etc/containers/containers.conf.d/90-wsl-firewall.conf` dentro de `podman-machine-default`, permitiendo `podman-compose up -d` estable con mapeo de puertos a `127.0.0.1:10000` y `127.0.0.1:5432`.
- **Nota Azurite:** Se añadió `--skipApiVersionCheck` al comando de Azurite en `compose.yaml` para compatibilidad con `azure-storage-blob 12.31.1` (API version `2026-10-06`).
- **Siguiente paso:** Iniciar Bloque 2 (Harness `Pydantic AI`, `ModelFactory`, glosario *EvoOntology*, `EvaluationGate` y REPL).
