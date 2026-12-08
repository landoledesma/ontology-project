# Caso 8 · Auditoría de sobrecobros 3PL contra tarifario contratado (`3PL-US`)

**Ámbito:** Caso de control 7 de [preguntas.md](../../demo/preguntas.md) · Llave `three_pl_audit` en `expected.json` · Pregunta 15 de [preguntas.md](../../demo/preguntas.md) (Palanca: **Reducir costos**).  
**Objetivo:** Auditar las líneas de facturación de transporte de `3PL-US` del 1 al 12 de noviembre de 2026 en `SHOP-US` contra el tarifario contractual (`operations/3pl_rate_card` y `3pl_rate_card.md`), los pesos reales del catálogo (`catalog/variant_mapping`) y el estado real de los pedidos Shopify, para generar un expediente verificable de discrepancias reclamables como crédito sin alterar las cifras contables ni los casos de control previos.

> **Dependencias compartidas (reutilizadas):**
> - Catálogo canónico con `weight_g` por variante de [Caso 1](./caso-01-v001-compras.md).
> - Pedidos Shopify (incluyendo estado `cancelled` vs. `paid`) y líneas de [Caso 2](./caso-02-reembolso-tardio.md).
> - Ingesta de `fulfillment/shipping_invoices` de [Caso 3](./caso-03-buen-fin-contribucion.md) y facturas `quickbooks/bills` (`CARRIER-2026-11-xx`) de [Caso 4](./caso-04-caja-vencimiento-liquidacion.md).
> - Arquitectura del arnés y control de acceso en [harness.md](../harness.md).

---

### Cifras y evidencia de control (`2026-11-01` a `2026-11-12` · `SHOP-US`)
- **Tarifario contratado (`operations/3pl_rate_card` y `3pl_rate_card.md`, vigente desde `2024-11-01`):**
  - `SHOP-US` · Paquete estándar (`<= 300 g`): flete doméstico `USD 4.80–6.65` + `USD 0.88/unidad` de *pick & pack*, **sin recargo de sobrepeso**.
  - `SHOP-US` · Paquete pesado (`> 300 g`): recargo `oversize_weight_surcharge` de **`+USD 4.20`** únicamente si `SUM(variant.weight_g * line.qty) > 300 g`.
  - Pedidos cancelados antes de despacho (`status = cancelled`, sin `shipment_id`): cargo contractual permitido **`USD 0.00`**.
- **Discrepancias auditables (disponibles desde el primer corte `2026-11-23T14:00:00Z`):**
  - **`oversize_weight_surcharge` indebidos (`OVS-*`):** **`58` líneas** × `USD 4.20` = **`USD 243.60`** (`24,360` centavos) en pedidos `SHOP-US` con *Collar Albor* (`P-02`: `V-005`–`V-008`), cuyo peso real máximo por pedido fue **`167 g`** (muy por debajo de `300 g`).
  - **`cancelled_order_pick_fee` indebidos (`CAN-*`):** **`6` líneas** × `USD 2.50` = **`USD 15.00`** (`1,500` centavos) en pedidos `SHOP-US` con `status = cancelled` (sin despacho real).
  - **Total disputable y reclamable a `SUP-3PL-US`:** **`64` líneas = `USD 258.60`** (`25,860` centavos), ya reflejadas en las facturas diarias `CARRIER-2026-11-xx` de QuickBooks.
- **Error que detecta:** Aceptar las facturas del 3PL sin contrastar el peso real del catálogo ni el estado del pedido; generar falsos positivos en pedidos legítimos `outbound_freight`; o reportar la discrepancia detectada como «crédito ya cobrado» antes de que el 3PL lo acredite.

---

## Pasos de implementación

1. **Bronze (tu código Python)**
   - **Qué haces:** Seleccionas en `manifest.json`:
     - `operations/3pl_rate_card/global/2024-11/data.csv`
     - `operations/documents/global/snapshot-2026-11-23T140000Z/3pl_rate_card.md`
     - `catalog/variant_mapping/global/2024-11/data.csv` (`variant_id`, `product_id`, `weight_g`)
     - `shopify/orders_bulk/shopify-us/snapshot-2026-11-23T140000Z/data.jsonl` *(pedidos `paid` y `cancelled` con sus líneas)*
     - `fulfillment/shipping_invoices/3pl-us/snapshot-2026-11-23T140000Z/data.csv` *(incluye `outbound_freight`, `oversize_weight_surcharge` y `cancelled_order_pick_fee`)*
     - `quickbooks/bills/qbo-usd/snapshot-2026-11-23T140000Z/page-*.json` *(facturas diarias `CARRIER-2026-11-xx`)*
   - **Repos que entran:** Ninguno.

2. **Silver (Python + `dbt-duckdb` sobre Parquet + *Semantica* opcional)**
   - **Qué haces:**
     - Calculas por `order_id` el **peso real despachado del pedido**: `peso_real_pedido_g = SUM(line.quantity * variant.weight_g)` usando el maestro `catalog/variant_mapping`.
     - Normalizas las reglas contractuales de `operations/3pl_rate_card` por `(pool_id, route_id, tier)` conservando `max_weight_g`, `surcharge_usd_cents` y `applies_to_cancelled`.
     - Clasificas cada fila de `fulfillment/shipping_invoices` (`known_at <= T`) según su `fee_type` (`outbound_freight`, `oversize_weight_surcharge`, `cancelled_order_pick_fee`, `return_freight`) y la enlazas con el estado real del pedido (`paid` vs. `cancelled`) y su factura diaria `CARRIER-YYYY-MM-DD`.
   - **Qué aplicas de *Semantica*:** Opcionalmente en clientes reales para homologar conceptos libres de facturas 3PL (ej. *"Dim Weight Fee"*, *"Oversize Handling"*) contra las categorías del tarifario; en Brumaveta `fee_type` ya viene estructurado.

3. **Gold (tus modelos `dbt-duckdb` y vistas SQL en DuckDB)**
   - **Qué haces:**
     - `gold_auditoria_3pl_lineas(periodo, route_id, T)`: evalúa cada línea de `shipping_invoices` contra `3pl_rate_card` y devuelve `invoice_line_id`, `order_id`, `shipment_id`, `fee_type`, `peso_real_pedido_g`, `estado_pedido`, `monto_facturado_usd_cents`, `monto_contractual_usd_cents`, `sobrecobro_usd_cents` y `motivo_disputa`.
     - `gold_resumen_disputas_3pl(periodo, route_id, T)`: agrega por `motivo_disputa` y `product_id` las `58` líneas `oversize_weight_surcharge` (`USD 243.60`, peso máximo `167 g`) y las `6` líneas `cancelled_order_pick_fee` (`USD 15.00`), con total **`64` líneas / `USD 258.60`** y trazabilidad a la factura QuickBooks correspondiente.
   - **Repos que entran:** Ninguno; toda la auditoría es aritmética determinista en SQL.

4. **Ontología y evidencia (`RDFLib` + `pySHACL` + *OntoBricks* y *TrustGraph*)**
   - **Qué reutiliza de Casos 1–4:** `of:Pedido`, `of:LineaPedido`, `of:Variante`, `of:Envio`, `of:Ruta`, `of:FacturaProveedor`.
   - **Qué nodos y relaciones agrega a `ontologia.ttl` y `restricciones.ttl`:**
     - **Nuevos nodos:** `of:Tarifario3PL` (vinculado a `SUP-3PL-US` y `3pl_rate_card.md`) y `of:DisputaCargo3PL` (estado `detectada` → `validada` → `reclamada` → `acreditada`).
     - **Relaciones:** `of:DisputaCargo3PL → of:cuestionaLinea → of:CargoTransporte`, `of:DisputaCargo3PL → of:refierePedido → of:Pedido`, `of:DisputaCargo3PL → of:respaldadaEnTarifario → of:Tarifario3PL`.
     - **Validación SHACL:** Toda instancia `of:DisputaCargo3PL` exige `of:montoDisputableUsdCents > 0`, referencia a `of:Tarifario3PL`, localizador `prov:wasDerivedFrom` de la línea facturada y estado explícito (`detectada` nunca equivale a crédito recibido).
   - **Evidencia `PROV-O`:** Enlaza cada cargo disputable con su fila exacta en `fulfillment/shipping_invoices`, el peso `weight_g` en `catalog/variant_mapping`, la cláusula de `3pl_rate_card.md` y la factura `CARRIER-2026-11-xx` en QuickBooks.

5. **Capa semántica y harness (referencia a [harness.md](../harness.md))**
   - Reutiliza [harness.md](../harness.md) sin añadir un segundo agente y agrega:
     - **Glosario (*EvoOntology*):** `tarifario_3pl_vigente`, `peso_real_pedido_g`, `sobrecobro_3pl_disputable`, `cargo_pedido_cancelado` y `expediente_reclamo_3pl`.
     - **Herramientas tipadas:** `gold_auditoria_3pl_lineas` y `gold_resumen_disputas_3pl`, con salida en formato de expediente listo para revisión de Finanzas/Operaciones *(la marca reclama y negocia el crédito; el agente no envía reclamos automáticos al 3PL)*.
     - **Compuerta de rol:** Disponible para **Dirección / Finanzas**; **bloqueado** para **Marketing** y **Soporte** (expone costos y facturas de proveedor).
     - **`EvaluationGate`:** valida contra `expected.json -> cases.three_pl_audit` las `58` líneas de sobrepeso (`USD 243.60`, peso máximo `167 g`), las `6` líneas de pedidos cancelados (`USD 15.00`) y el total de **`64` líneas / `USD 258.60`** con cero falsos positivos.
