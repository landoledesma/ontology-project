# Caso 1 · Disponibilidad de `V-001` para promoción (`Compras`)

**Ámbito:** Caso de control 1 (`shared_inventory`) · Preguntas 8 y 9 de [preguntas.md](../../demo/preguntas.md).  
**Objetivo:** Reconstruir el stock vendible de `V-001` (*Pulsera Órbita*) en el inventario compartido `FBA-US`, su ritmo de despachos en EE. UU. y México, la exposición de la promoción `BF-2026-AMAZON` y el cambio de fecha de `PO-DEMO-20261116` en los dos cortes del 23 de noviembre de 2026 (`14:00` y `18:30 UTC`).

> **Base fundacional:** Este caso crea la primera versión del pipeline (`Bronze → Silver → Gold`), la **Ontología v1** (`ontologia.ttl` + `restricciones.ttl`) y la primera batería del [harness.md](../harness.md). Los casos 2 al 7 se apoyan directamente en esta base.

---

### Cifras y evidencia de control
- **14:00 UTC (`snapshot-2026-11-23T140000Z`):** `141` físicas − `2` reservadas = **`139` vendibles** en `FBA-US`. Despachos últimos 7 días completos (`16–22 nov UTC`): `21` (`AMZ-US`) + `26` (`AMZ-MX-REMOTE`) = `47` (`47 ÷ 7 ≈ 6.71 uds/día`) → cobertura **`20.70` días**. `PO-DEMO-20261116` (`120` uds) prevista para **`27 de noviembre`** (`2026-11-27T10:00:00Z`), mismo día en que inicia `BF-2026-AMAZON` en EE. UU.
- **18:30 UTC (`delta-2026-11-23T183000Z`):** `141` físicas − `4` reservadas = **`137` vendibles** → cobertura **`20.40` días**. La llegada de `PO-DEMO-20261116` pasa al **`3 de diciembre`** (`2026-12-03T10:00:00Z`), conocida a las `16:00 UTC`, con cita obligatoria a la revisión, a la página 1 de `supplier_eta_update.pdf` y al correo operativo del proveedor (`email_supplier_v001_batch_terms.md`, que además advierte MOQ de `150` uds y `+4 %` en costo para el siguiente lote de diciembre) *(prohibido citar estos avisos a las 14:00 UTC)*.
- **Error que detecta:** Duplicar stock de `FBA-US` por marketplace, sumar las `120` unidades de la compra abierta al disponible actual, o filtrar el aviso de las `16:00` en la ficha de las `14:00`.

---

## Pasos de implementación

1. **Bronze (tu código Python)**
   - **Qué haces:** Validas [brumaveta-raw.zip](../../demo/dataset/brumaveta-raw.zip) con `verify_dataset.py`, descomprimes `raw/`, `manifest.json` y `expected.json` (reservando `expected.json` fuera del alcance del agente). Seleccionas desde `manifest.json` únicamente los archivos del ámbito Compras disponibles con `extracted_at <= T`:
     - `catalog/variant_mapping/global/2024-11/data.csv`
     - `operations/routes/global/2024-11/data.csv`
     - `amazon/remote_fulfillment_eligibility/amazon-us/2024-11/data.tsv`
     - `amazon/fba_inventory_daily/amazon-us/.../data.tsv`
     - `fulfillment/inventory_movements/fba-us/.../data.csv`
     - `amazon/fba_customer_shipments/amazon-us/.../data.tsv` y `amazon-mx/.../data.tsv`
     - `operations/promotions/global/.../data.csv`
     - `operations/purchase_orders/us/.../data.csv`
     - `operations/documents/global/delta-2026-11-23T183000Z/supplier_eta_update.pdf`
     - `operations/documents/global/delta-2026-11-23T183000Z/email_supplier_v001_batch_terms.md` *(correo operativo de `SUP-FILO` con el ajuste de ETA y condiciones MOQ/`+4 %` para el siguiente lote de `V-001`)*
   - **Control:** Verificas SHA-256, tamaño y conteo por archivo y conservas el localizador de origen (ruta + número de fila en CSV/TSV; `document_ref` + página 1 para el PDF).
   - **Repos que entran:** Ninguno.

2. **Silver (tu SQL/Python + *Semantica* opcional)**
   - **Qué haces:**
     - Unificas los identificadores de `V-001` mediante `catalog/variant_mapping` (`sku = BRV-001`, `shopify_variant_id = gid://shopify/ProductVariant/41000000001`, `asin = B0BRV00001`, `fnsku = X0BRV00001`) y compruebas `amazon_mx_eligible = 1` junto con `remote_fulfillment_eligibility`.
     - Mapeas las rutas `AMZ-US` y `AMZ-MX-REMOTE` desde `operations/routes` al único grupo físico `FBA-US`.
     - Separas las fechas por corte (`occurred_at`/`ordered_at`, `known_at`, `extracted_at`) en particiones Silver para conservar las dos versiones de `PO-DEMO-20261116` (`open` conocida el `2026-11-16T12:00:00Z` vs. `eta_updated` conocida el `2026-11-23T16:00:00Z`).
   - **Qué aplicas de *Semantica*:** Nada en Brumaveta porque `catalog/variant_mapping` ya entrega maestro único. Queda en reserva (`TextNormalizer` y `DuplicateDetector`) para tiendas reales con SKUs sucios.

3. **Gold (tus modelos `dbt-duckdb` y vistas SQL en DuckDB)**
   - **Qué haces:**
     - Reconstruyes existencias físicas (`on_hand_delta`) y reservas (`committed_delta`) desde `fulfillment/inventory_movements` para `FBA-US` y concilias contra `amazon/fba_inventory_daily`.
     - Publicas vistas SQL versionadas parametrizadas por corte `T`:
       - `gold_stock_vendible(T)`: `available = on_hand - committed` por `variant_id` y `pool_id` (`139` a las `14:00`, `137` a las `18:30`).
       - `gold_cobertura_dias(T)`: `available / (despachos_ultimos_7_dias_completos_utc / 7.0)` sumando ambos mercados (`AMZ-US` + `AMZ-MX-REMOTE` = `47 ÷ 7`). Devuelve `20.70` y `20.40` días; si el ritmo es `0`, devuelve `«sin ritmo observable»`.
       - `gold_reposicion_abierta(T)`: versión vigente de `PO-DEMO-20261116` (`known_at <= T AND extracted_at <= T`), manteniendo las `120` unidades fuera del stock vendible actual.
   - **Repos que entran:** Ninguno; toda la aritmética vive en SQL.

4. **Ontología v1 y evidencia (`RDFLib` + `pySHACL` + *OntoBricks* y *TrustGraph*)**
   - **Qué construyes aquí (primera versión de `ontologia.ttl` y `restricciones.ttl`):**
     - **Nodos base:** `of:Producto`, `of:Variante`, `of:Publicacion`, `of:Ruta`, `of:GrupoStock`, `of:ObservacionStock`, `of:MovimientoStock`, `of:Promocion`, `of:OrdenCompra`, `of:RevisionETA`, `of:Evidencia`.
     - **Relaciones clave:** `Promoción → Variante ← OrdenCompra → RevisionETA → Evidencia` y `Ruta → GrupoStock` (`AMZ-US` y `AMZ-MX-REMOTE` convergen en `FBA-US`).
     - **Grafos por corte en TriG:** `bv:corte-20261123T1400Z` (con ETA `2026-11-27T10:00:00Z`) y `bv:corte-20261123T1830Z` (con `bv:PO-DEMO-20261116 of:revisionActual bv:rev-PO-DEMO-20261116-20261123T1600Z`).
     - **Validación SHACL (`restricciones.ttl`):** una sola `of:revisionActual` por orden y corte; toda `of:RevisionETA` exige `prov:wasDerivedFrom` (si falta evidencia o hay dos fechas vigentes, bloquea la publicación).
   - **Patrones reutilizados:** flujo de trabajo de *OntoBricks* (*modelar → mapear → validar SHACL → publicar*) y modelo de procedencia `PROV-O` de *TrustGraph* (`prov:wasDerivedFrom`) atando la revisión a la fila 2 de `raw/operations/purchase_orders/us/delta-2026-11-23T183000Z/data.csv` y a la página 1 de [supplier_eta_update.pdf](../../demo/documentos/supplier_eta_update.pdf).

5. **Capa semántica y harness (referencia a [harness.md](../harness.md))**
   - Sigue la arquitectura de 5 pasos definida en [harness.md](../harness.md). Para este caso solo conectas al arnés:
     - **Glosario (*EvoOntology*):** términos `stock_vendible`, `ritmo_7d`, `cobertura_dias`, `revision_eta_vigente` y `promocion_expuesta`.
     - **Herramientas tipadas:** consultas SQL sobre `gold_stock_vendible`, `gold_cobertura_dias` y `gold_reposicion_abierta`; consulta SPARQL de `of:revisionActual` sobre el grafo del corte `T`; lector `PROV-O` para `supplier_eta_update.pdf` (pág. 1); y **Simulador de escenarios** para recalcular cobertura si Compras acelera la demanda esperada durante `BF-2026-AMAZON`.
     - **Skill y entregable:** skill *Ficha de Compras por corte* (entrega cifras, corte, supuesto `47 ÷ 7`, fuentes y decisión pendiente sobre cuánto acelera la promo).
     - **`EvaluationGate`:** agrega la regresión comparando los cortes `14:00` vs `18:30 UTC` para `V-001` contra `expected.json -> cases.shared_inventory`.
