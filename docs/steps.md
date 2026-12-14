> **Nota histórica (v1 → v2):** Este documento corresponde al plan de diseño inicial (v1, con `RDFLib`/`pySHACL`/`TriG`). En la implementación vigente **v2 (Bloque 5)**, el motor de grafo y búsqueda migró a **PostgreSQL 16 + Apache AGE 1.5.0 (openCypher)** con validación bloqueante transaccional (`graph_validator.py`) e índice documental `ontology.evidence_index` (FTS + `pg_trgm`). Consulta [SPEC.md](../implementation/SPEC.md) y [bloque-05-v2-age-primitivas-completado.md](../implementation/bitacora/bloque-05-v2-age-primitivas-completado.md) para la arquitectura activa.

---

### Plan 1 · Pipeline de datos y ontología (`V-001` como base y extensión a Casos 2–9)

El objetivo del pipeline es transformar `raw/` en **artefactos deterministas y auditables** que luego cualquier consumidor (el arnés, una prueba Text-to-SQL o un tablero) pueda leer sin tocar los originales:

1. **Bronze (tu código Python)**
   - **Qué haces:** Verificas [brumaveta-raw.zip](../demo/dataset/brumaveta-raw.zip) con `verify_dataset.py`, descomprimes `raw/` y `manifest.json` (reservando `expected.json` fuera del alcance del agente), y armas un lector (`read_raw(path) -> bytes`) que valide SHA-256, conteos y guarde el localizador de cada dato (archivo + fila CSV/TSV, ruta JSON/JSONL o página PDF).
   - **Repos que entran:** Ninguno.
2. **Silver (Python + `dbt-duckdb` sobre Parquet + *Semantica* opcional)**
   - **Qué haces:** Limpias formatos, separas mercado vs. almacén (`AMZ-US` y `AMZ-MX-REMOTE` convergen en `FBA-US`), aplicas FX y bitemporalidad por corte (`effective_at`, `known_at`, `extracted_at`) y unes IDs con `catalog/variant_mapping`.
   - **Qué aplicas de Semantica:** Nada en Brumaveta (el catálogo ya trae maestro). Solo importas en Python `TextNormalizer` y `DuplicateDetector` cuando conectes tiendas reales con catálogos sucios, enviando dudas a revisión humana para no fusionar registros distintos (como las dos facturas iguales de `PO-00663`).
3. **Gold (tus modelos `dbt-duckdb` y vistas SQL en DuckDB)**
   - **Qué haces:** Publicas vistas SQL versionadas para calcular `vendibles` (físico − reservado) y `cobertura` en días. Debe darte `139` / `20.70` días (14:00 UTC) y `137` / `20.40` días (18:30 UTC).
   - **Repos que entran:** Ninguno; toda la aritmética vive en SQL.
4. **Ontología y evidencia (Python local + patrones de *OntoBricks* y *TrustGraph*)**
   - **Qué haces:** El diseño del vocabulario (`ontologia.ttl`) y las reglas (`restricciones.ttl`) en **Turtle** se fija desde el Caso 1, pero la instanciación y publicación del grafo ocurre **después de Silver/Gold** usando los IDs limpios. Con `RDFLib` y `pySHACL` generas un grafo nombrado por corte en **TriG** (un archivo RDF que permite múltiples grafos nombrados por corte `T` en la misma base) conectando `Promoción → Variante ← Orden → RevisiónETA → Evidencia`.
   - **Qué papel cumple PostgreSQL:** Registra lotes, cursores, versiones publicadas de Gold/ontología y metadatos de linaje (y en piloto Azure aporta aislamiento por tienda). La analítica pesada sigue en DuckDB sobre Parquet y el grafo local en Turtle/TriG.
   - **Qué aplicas de OntoBricks:** Solo su flujo de trabajo (*modelar → mapear a IDs de tus tablas → validar con SHACL → publicar en Git*). No usas su código (su licencia limita el uso a Databricks).
   - **Qué aplicas de TrustGraph:** Solo su modelo de procedencia **PROV-O** (`prov:wasDerivedFrom`) para atar la revisión de `PO-DEMO-20261116` a su fila del CSV y a la página 1 de [supplier_eta_update.pdf](../demo/documentos/supplier_eta_update.pdf). *(El motor completo de TrustGraph con Document/Ontology RAG solo entra después si crece mucho el volumen de PDFs).*
5. **Extensión incremental (Casos 2 al 9)**
   - Una vez cerrado y validado el Caso 1 (`V-001` Compras), los casos 2 al 9 (documentados en [casos/README.md](./casos/README.md)) extienden **el mismo pipeline y la misma ontología** por dominios acumulativos sin duplicar infraestructura:
     - **Caso 2:** pedidos, líneas, reembolsos y pagos Shopify con bitemporalidad.
     - **Caso 3:** pedidos Amazon, pauta Meta/Google con FX diario, importación y recargo agregado de ruta.
     - **Casos 4 y 5:** contabilidad QuickBooks (`Bills`, `Deposits`, `settlement_estimates`) y cadena `OrdenCompra → Recepcion → FacturaProveedor` (`PO-00663`).
     - **Caso 6:** conciliación de factura Meta, tríada de devolución (reembolso vs. flete vs. restock), políticas, correos 3PL y tickets/reseñas.
     - **Casos 7, 8 y 9:** antigüedad de stock (`V-076`), auditoría contra tarifario 3PL y embudo web móvil (`CRO` y poscompra).

---

### Contrato de salida hacia el Plan 2 (Arnés desacoplado)

El pipeline termina su trabajo cuando deja publicados y validados estos artefactos de solo lectura para cada corte `T`:
- Tablas/vistas **DuckDB sobre Parquet** (Silver y Gold).
- Vocabulario `ontologia.ttl`, reglas `restricciones.ttl` y grafos por corte en **TriG** validados con `pySHACL`.
- Índice de localizadores **PROV-O** (archivo + fila/ruta/página) y bitácora de versiones en **PostgreSQL**.

El diseño completo del agente (**Data Analyst Agent** con LangGraph + Pydantic + Model Routing), el experimento comparativo **Text-to-SQL vs. Ontología** y la estrategia de pruebas (CLI, REPL, MCP y futura UI) viven de forma independiente en **[harness.md](./harness.md)**.