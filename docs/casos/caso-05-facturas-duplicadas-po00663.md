# Caso 5 · Dos facturas con el mismo importe (`PO-00663`)

**Ámbito:** Caso de control 5 · Pregunta 13 de [preguntas.md](../../demo/preguntas.md).  
**Objetivo:** Explicar por qué existen dos facturas del proveedor `SUP-FILO` por exactamente **`USD 937.20`** asociadas a la orden `PO-00663` (`132` uds de `V-001` en `3PL-US`), demostrar qué factura queda pendiente en el corte de las `14:00 UTC` (`BILL-00712`) y cómo cambia a pagada a las `18:30 UTC` (`BP-BILL-00712`), trazando toda la evidencia hasta los tres PDF de octubre.

> **Dependencias compartidas (reutilizadas):**
> - `of:OrdenCompra`, `of:Variante` (`V-001`) y `of:GrupoStock` (`3PL-US`) de [Caso 1](./caso-01-v001-compras.md).
> - Contratos de `QuickBooks` (`bills` y `bill_payments`) y nodos `of:FacturaProveedor` / `of:PagoFactura` de [Caso 4](./caso-04-caja-vencimiento-liquidacion.md).
> - Arquitectura del arnés en [harness.md](../harness.md).

---

### Cifras y evidencia de control
- **Orden de compra:** `PO-00663` (`132` uds de `V-001`, costo unitario `USD 14.20`, destino `3PL-US`, `SUP-FILO`, `terms_days = 30`).
- **Dos recepciones parciales:**
  - `R-00706` (`2026-10-19T10:00:00Z`, `66` uds) → factura `BILL-00706` (`USD 937.20`, vence `2026-11-18`, pagada antes del `23 nov` → `Balance = 0` en ambos cortes).
  - `R-00712` (`2026-10-23T10:00:00Z`, `66` uds) → factura `BILL-00712` (`USD 937.20`, vence `2026-11-22`):
    - **14:00 UTC:** **`Balance = USD 937.20`** (pendiente).
    - **18:30 UTC:** **`Balance = USD 0.00`** (pagada el `2026-11-23T17:00:00Z` mediante `BP-BILL-00712`).
- **Documentos PDF:** `supplier_split_delivery.pdf` (`PO-00663`), `invoice_inventory_receipt_1.pdf` (`R-00706`), `invoice_inventory_receipt_2.pdf` (`R-00712`).
- **Error que detecta:** Deduplicar facturas por coincidir en proveedor e importe (`USD 937.20`), o sobrescribir el saldo histórico de las `14:00 UTC` al ingestar `BP-BILL-00712` en las `18:30 UTC`.

---

## Pasos de implementación

1. **Bronze (tu código Python)**
   - **Qué haces:** Seleccionas en `manifest.json` los extractos de compras, recepciones, pagos de QuickBooks y los tres PDFs de octubre de 2026:
     - `operations/purchase_orders/us/2026-10/data.csv`
     - `operations/receipts/us/2026-10/data.csv`
     - `fulfillment/inventory_movements/3pl-us/2026-10/data.csv`
     - `quickbooks/bills/qbo-usd/{2026-10, snapshot-2026-11-23T140000Z, delta-2026-11-23T183000Z}/page-001.json`
     - `quickbooks/bill_payments/qbo-usd/{snapshot-2026-11-23T140000Z, delta-2026-11-23T183000Z}/page-001.json`
     - `operations/documents/global/2026-10/supplier_split_delivery.pdf`
     - `operations/documents/global/2026-10/invoice_inventory_receipt_1.pdf`
     - `operations/documents/global/2026-10/invoice_inventory_receipt_2.pdf`
   - **Repos que entran:** Ninguno.

2. **Silver (tu SQL/Python + *Semantica*)**
   - **Qué haces:**
     - Conservas las dos revisiones de `PO-00663` (`expected_at`: `2026-10-19` → `2026-10-23`) y las dos recepciones `R-00706` (`66`) y `R-00712` (`66`), enlazándolas a sus movimientos `purchase_receipt` en `3PL-US`.
     - Unes cada `Bill` por `PrivateNote` (`R-00706` / `R-00712`) con su `receipt_id` y cada `BillPayment` por `Line[].LinkedTxn.TxnId` con `Bill.Id` (`BP-BILL-00712` → `BILL-00712`).
     - Versionas el campo `Balance` de cada `Bill` por corte (`extracted_at` y `MetaData.LastUpdatedTime`): `BILL-00712` mantiene `Balance = 937.20` hasta `14:00` y actualiza a `Balance = 0` en el delta `18:30`.
   - **Qué aplicas de *Semantica*:** Regla explícita para `DuplicateDetector`: **nunca fusionar registros distintos por igualdad de importe (`USD 937.20`) y proveedor (`SUP-FILO`)**. Si en un cliente real faltara el folio en `PrivateNote` y hubiera dos recepciones compatibles, se envía a revisión humana en lugar de deduplicar automáticamente.

3. **Gold (tus modelos `dbt-duckdb` y vistas SQL en DuckDB)**
   - **Qué haces:** Publicas la vista `gold_conciliacion_po_facturas(T)` que devuelve por orden de compra y corte:
     - `cantidad_pedida` (`132`), `cantidad_recibida_acumulada` (`66 + 66 = 132`), `cantidad_facturada` y `total_facturado_usd` (`937.20 + 937.20 = 1,874.40`).
     - Detalle por factura al corte `T`: `BILL-00706` (`Balance = 0.00` en ambos cortes) y `BILL-00712` (`Balance = 937.20` a las `14:00`; `Balance = 0.00` a las `18:30`, con referencia `BP-BILL-00712`).
   - **Repos que entran:** Ninguno.

4. **Ontología y evidencia (`RDFLib` + `pySHACL` + *OntoBricks* y *TrustGraph*)**
   - **Qué reutiliza de Casos 1 y 4:** `of:OrdenCompra`, `of:Variante`, `of:GrupoStock` (`3PL-US`), `of:FacturaProveedor` y `of:PagoFactura`.
   - **Qué nodos y relaciones agrega a `ontologia.ttl` y `restricciones.ttl`:**
     - **Nuevo nodo:** `of:Recepcion`.
     - **Relaciones:** `of:OrdenCompra → of:tieneRecepcion → of:Recepcion` (`PO-00663` → `R-00706`, `R-00712`); `of:Recepcion → of:facturadaPor → of:FacturaProveedor`; `of:PagoFactura → of:liquidaFactura → of:FacturaProveedor`.
     - **Validación SHACL:** Prohíbe fusionar o colapsar dos instancias `of:FacturaProveedor` con distinto `Id` contable o distinto `PrivateNote`/folio; exige que la suma de recepciones respaldadas no exceda `cantidad_pedida` sin alerta y que toda `of:Recepcion` y `of:FacturaProveedor` apunte a `prov:wasDerivedFrom`.
   - **Evidencia `PROV-O`:** Enlaza la cadena completa a la página 1 de [supplier_split_delivery.pdf](../../demo/documentos/supplier_split_delivery.pdf), página 1 de [invoice_inventory_receipt_1.pdf](../../demo/documentos/invoice_inventory_receipt_1.pdf), página 1 de [invoice_inventory_receipt_2.pdf](../../demo/documentos/invoice_inventory_receipt_2.pdf) y al registro `BP-BILL-00712` en `raw/quickbooks/bill_payments/qbo-usd/delta-2026-11-23T183000Z/page-001.json`.

5. **Capa semántica y harness (referencia a [harness.md](../harness.md))**
   - Reutiliza [harness.md](../harness.md) y agrega:
     - **Glosario (*EvoOntology*):** `recepcion_parcial`, `saldo_factura_al_corte` y `pago_aplicado`.
     - **Herramientas tipadas:** consulta SQL sobre `gold_conciliacion_po_facturas(T)` y consulta SPARQL que recorre `OrdenCompra → Recepcion → FacturaProveedor ← PagoFactura` con sus PDFs enlazados.
     - **Skill y permiso:** skill *Conciliación de facturas por recepción* (accesible a **Finanzas**, **Compras** y **Dirección**; denegado a **Marketing**).
     - **`EvaluationGate`:** verifica que ambas facturas de `USD 937.20` sobreviven por separado y que `BILL-00712` pasa de `937.20` (`14:00`) a `0` (`18:30`).
