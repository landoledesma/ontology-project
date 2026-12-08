# Caso 6 · Publicidad (`META-2026-11`), devoluciones y consulta de Soporte (`CARRIER-2026-11-23-DELTA`)

**Ámbito:** Caso de control 6 · Preguntas 6, 7 y 14 de [preguntas.md](../../demo/preguntas.md) + lente de consulta de solo lectura para **Soporte** (sin crear un segundo agente ni automatizar respuestas a tickets).  
**Objetivo:** Conciliar la factura mensual de Meta (`META-2026-11`, `USD 3,371.14`) con el gasto diario en `USD` y `MXN` sin contarlo dos veces; vincular los dos fletes de devolución de `USD 7.35` (`CARRIER-2026-11-23-DELTA`) a sus pedidos Shopify separando reembolso, flete de retorno y reincorporación física; y unir esos hechos con **políticas operativas**, **correos del 3PL**, **tickets** y **reseñas** para explicar el *«por qué»* detrás de las devoluciones y validar si cada cargo cumple política —dejando lista la misma fuente para un futuro agente de Customer Support.

> **Dependencias compartidas (reutilizadas):**
> - Pedidos, reembolsos y movimientos físicos de [Caso 2](./caso-02-reembolso-tardio.md).
> - Ingesta de `meta_ads/campaign_insights`, `operations/fx`, `fulfillment/shipments` y `fulfillment/shipping_invoices` de [Caso 3](./caso-03-buen-fin-contribucion.md).
> - Contratos de `quickbooks/bills` y nodo `of:FacturaProveedor` de [Caso 4](./caso-04-caja-vencimiento-liquidacion.md).
> - Arquitectura del arnés y compuerta de rol `Soporte` en [harness.md](../harness.md).

---

### Cifras y evidencia de control
- **Conciliación Meta Ads (`1–23 nov 2026`):**
  - `meta-us`: **`USD 1,348.70`**
  - `meta-mx`: **`MXN 36,864.75`** convertidos al FX diario por línea de campaña y día (`ROUND_HALF_UP`) = **`USD 2,022.44`**
  - Suma diaria total = **`USD 3,371.14`**, idéntica a `BILL-01557` (`PrivateNote = "META-2026-11"`, conocida el `2026-11-23T13:45:00Z`) y a `invoice_meta_ads.pdf`.
- **Fletes de devolución, contraste contra política y tickets (`CARRIER-2026-11-23-DELTA`, `known_at = 2026-11-23T16:28:04Z`):**
  - `BILL-01507` por **`USD 14.70`** (`invoice_return_freight.pdf`), desglosada en `shipping_invoices` en dos líneas de **`USD 7.35`**, contrastables contra `return_and_refund_policy.md`, `shipping_sla_policy.md`, `email_3pl_return_inspection_delta.md` y los dos tickets del delta (`delta-2026-11-23T183000Z/data.json`):
    - `RET-81000004668` → pedido `61000044156` (`V-012` del Caso 2, `SHOP-MX`, ticket **`TKT-00188`**, motivo `damaged`, `restockType = "NO_RESTOCK"`): **esperado y conforme a política** (daño al abrir; Brumaveta absorbe el flete de `USD 7.35` y no reincorpora la unidad).
    - `RET-81000004472` → pedido `61000042265` (`V-029`, `SHOP-MX`, cuenta `reseller-approved`, ticket **`TKT-00184`**, motivo `late_delivery`, genera `MV-0137626` `sellable_return` en `3PL-US`): **candidato a revisión / excepción contra política** (entregado en **5 días** —del `26 oct` al `31 oct`—, dentro del SLA estándar de `SHOP-MX` de `4–8` días en `shipping_sla_policy.md`, y perteneciente a cuenta `reseller`, por lo que `email_3pl_return_inspection_delta.md` solicita confirmar si hubo excepción autorizada para absorber los `USD 7.35`).
- **Contexto cualitativo por variante (Pregunta 7 · *el «por qué» detrás de la cifra*):**
  - `188` tickets totales en `support/tickets` (`26` archivos, `129` US y `57` MX históricos + `2` en el delta MX) + `3` archivos de temas de reseñas Amazon US (`B0BRV00001`–`B0BRV00003`):
    - `V-001` (*Pulsera Órbita*): `394` devoluciones (`6.1 %`), `16` tickets (`5 damaged`, `4 changed_mind`, `3 not_as_expected`, `3 late_delivery`, `1 size_fit`) + reseñas US `Clasp stiffness` (`16` menciones).
    - `V-002` (*Pulsera Órbita*): `295` devoluciones (`6.7 %`), `16` tickets (`4 late_delivery`, `4 damaged`, `3 size_fit`, `3 changed_mind`, `2 not_as_expected`) + reseñas US `Fit and sizing` (`22` menciones).
    - `V-014` (*Anillo Umbral*): `100` devoluciones (`9.3 %`), `11` tickets (`4 size_fit`, `3 not_as_expected`, `2 late_delivery`, `1 damaged`, `1 changed_mind`).
- **Error que detecta:** Sumar el importe de `BILL-01557` (`META-2026-11`) encima del gasto diario que ya explica; sustituir un reembolso por su flete de retorno; asumir que todo flete facturado es conforme a política sin revisar tránsito/SLA y segmento; o exponer datos financieros (`COGS`, facturas de proveedor, saldo) al rol `Soporte`.

---

## Pasos de implementación

1. **Bronze (tu código Python)**
   - **Qué haces:** Seleccionas en `manifest.json`:
     - `meta_ads/campaign_insights/{meta-us, meta-mx}/{2026-11, snapshot-2026-11-23T140000Z}/page-*.json`
     - `operations/fx/global/snapshot-2026-11-23T140000Z/data.csv`
     - `quickbooks/bills/qbo-usd/{snapshot-2026-11-23T140000Z, delta-2026-11-23T183000Z}/page-001.json` (`BILL-01557` y `BILL-01507`)
     - `fulfillment/shipments/global/.../data.csv` *(fechas `shipped_at` y `delivered_at` para validar SLA por ruta)*
     - `fulfillment/shipping_invoices/3pl-us/delta-2026-11-23T183000Z/data.csv`
     - `fulfillment/inventory_movements/3pl-us/snapshot-2026-11-23T140000Z/data.csv` (`MV-0137626`)
     - `crm/order_segments/shopify-us/.../data.csv` *(identifica cuentas `reseller` vs. `retail`)*
     - `support/tickets/shopify-us/{2024-11..snapshot-2026-11-23T140000Z, delta-2026-11-23T183000Z}/data.json` y `amazon/item_review_topics/amazon-us/.../*.json`
     - `operations/documents/global/snapshot-2026-11-23T140000Z/{invoice_meta_ads.pdf, return_and_refund_policy.md, shipping_sla_policy.md}`
     - `operations/documents/global/delta-2026-11-23T183000Z/{invoice_return_freight.pdf, email_3pl_return_inspection_delta.md, email_3pl_peak_surcharge_sla.md}`
   - **Repos que entran:** Ninguno.

2. **Silver (tu SQL/Python + *Semantica* opcional)**
   - **Qué haces:**
     - Conviertes cada registro de `meta_ads/campaign_insights` en `2026-11` usando `operations/fx` del `date_start` del registro y redondeo `ROUND_HALF_UP` al centavo de `USD`, conservando moneda original (`USD` o `MXN`), tasa y fecha.
     - Etiquetas `BILL-01557` (`META-2026-11`) con rol contable `respaldo_factura_medios` para impedir doble suma frente al gasto diario de `meta-us` + `meta-mx`.
     - En `fulfillment/shipping_invoices`, para líneas con `fee_type = "return_freight"` (donde `shipment_id` y `route_id` vienen vacíos), resuelves el enlace hacia `shopify/orders_bulk` mediante `order_id` (`61000042265` y `61000044156`) marcando explícitamente `enlace_ruta_via = "order_id"`.
     - Mantienes en tablas/entidades separadas: (a) `Reembolso` (`81000004472` / `81000004668`), (b) `CargoFleteRetorno` (`RET-*`, `USD 7.35`), (c) `MovimientoStock` (`MV-0137626` solo cuando `restockType = "RETURN"`), y (d) `TicketSoporte` (`TKT-00184` / `TKT-00188` al corte `18:30 UTC`).
     - Calculas `dias_transito_observados = delivered_at - shipped_at` y `dias_desde_entrega = returned_at - delivered_at` contra los umbrales de `shipping_sla_policy.md` y `return_and_refund_policy.md`, respetando `known_at <= T` también para tickets y correos operativos.
   - **Qué aplicas de *Semantica*:** Opcionalmente, en clientes reales, normalización de textos libres en `support/tickets`, reseñas y correos de 3PL; en Brumaveta `category` y `reason` ya vienen estandarizados.

3. **Gold (tus modelos `dbt-duckdb` y vistas SQL en DuckDB)**
   - **Qué haces:**
     - `gold_conciliacion_medios_factura(periodo, plataforma)`: compara `SUM(spend_usd_cents)` por cuenta (`meta-us`: `134,870`, `meta-mx`: `202,244`) contra `Bill.TotalAmt` (`337,114` = `USD 3,371.14`) y expone la diferencia (`0`).
     - `gold_eventos_devolucion(T)`: une por `order_id` los hechos sin mezclarlos: `monto_reembolso`, `flete_retorno_usd_cents` (`735`), `unidades_reincorporadas` (`1` para `61000042265` vs. `0` para `61000044156`), `dias_transito`, `segmento`, `motivo_ticket`, `cumple_politica_flete` (`esperado` vs. `revisar_excepcion`) y `factura_flete_ref` (`CARRIER-2026-11-23-DELTA`).
     - `gold_motivos_devolucion_variante(T)`: agrega tasa de devolución, volumen de tickets por `category` y menciones de `item_review_topics` por variante/ruta para explicar el *por qué* detrás del costo de devoluciones.
     - `gold_consulta_soporte_pedido(order_id, T)`: vista de **solo lectura sin campos financieros sensibles** (`COGS`, margen ni facturas de proveedor) que entrega al rol `Soporte` el estado de pedido, despacho/SLA observado, ventana de devolución, reembolso, tickets asociados y reglas vigentes de `return_and_refund_policy.md` / `shipping_sla_policy.md`.
   - **Repos que entran:** Ninguno.

4. **Ontología y evidencia (`RDFLib` + `pySHACL` + *OntoBricks* y *TrustGraph*)**
   - **Qué reutiliza de Casos 2, 3 y 4:** `of:Pedido`, `of:Envio`, `of:Reembolso`, `of:MovimientoStock`, `of:Campaña`, `of:ObservacionGasto`, `of:PoliticaComercial` y `of:FacturaProveedor`.
   - **Qué nodos y relaciones agrega a `ontologia.ttl` y `restricciones.ttl`:**
     - **Nuevos nodos:** `of:CargoFleteRetorno` (subclase de costo logístico vinculable por `order_id`), `of:TicketSoporte`, `of:TemaReseña`, `of:PoliticaOperativa` (`return_and_refund_policy.md`, `shipping_sla_policy.md`) y `of:CorreoOperativo` (`email_3pl_return_inspection_delta.md`, `email_3pl_peak_surcharge_sla.md`, `email_supplier_v001_batch_terms.md`).
     - **Relaciones:**
       - `of:FacturaProveedor → of:conciliaGastoDe → of:Campaña / of:ObservacionGasto` (marca equivalencia contable vs. analítica para evitar doble conteo).
       - `of:Pedido → of:tieneReembolso → of:Reembolso`, `of:Pedido → of:tieneFleteRetorno → of:CargoFleteRetorno`, `of:Pedido → of:tieneTicket → of:TicketSoporte` y `of:Reembolso → of:generaReincorporacion → of:MovimientoStock` *(opcional, solo si hay `restock`)*.
       - `of:CargoFleteRetorno / of:Envio → of:evaluadoContra → of:PoliticaOperativa` y `of:CorreoOperativo → of:contextualiza → of:CargoFleteRetorno / of:RecargoRuta / of:OrdenCompra`.
     - **Validación SHACL:** Prohíbe reemplazar un `of:Reembolso` por un `of:CargoFleteRetorno` o exigir que todo reembolso tenga `of:MovimientoStock`; exige que `CargoFleteRetorno`, `TicketSoporte`, `PoliticaOperativa` y `CorreoOperativo` conserven `prov:wasDerivedFrom` y `of:conocidaDesde <= T`.
   - **Evidencia `PROV-O`:** Enlaza `META-2026-11` a la página 1 de [invoice_meta_ads.pdf](../../demo/documentos/invoice_meta_ads.pdf) y a las páginas JSON de `meta_ads/campaign_insights`; enlaza `CARRIER-2026-11-23-DELTA` a la página 1 de [invoice_return_freight.pdf](../../demo/documentos/invoice_return_freight.pdf), filas 2–3 de `shipping_invoices` delta, `MV-0137626`, tickets `TKT-00184`/`TKT-00188`, `email_3pl_return_inspection_delta.md` y las líneas correspondientes de `return_and_refund_policy.md` y `shipping_sla_policy.md`.

5. **Capa semántica y harness (referencia a [harness.md](../harness.md))**
   - Reutiliza [harness.md](../harness.md) sin añadir un segundo agente y agrega:
     - **Glosario (*EvoOntology*):** `gasto_diario_fx`, `factura_medios_conciliada`, `flete_retorno`, `reincorporacion_fisica`, `elegibilidad_devolucion`, `absorcion_flete_politica` y `cumplimiento_sla_ruta`.
     - **Herramientas tipadas:** consulta SQL de conciliación `META-2026-11`, consulta SQL/SPARQL de trazabilidad completa de devolución (reembolso + flete + restock + ticket + política + correo 3PL) y `gold_consulta_soporte_pedido(order_id, T)` accesible al rol `Soporte`.
     - **Compuerta de rol (`Business Analyst` vs. `Soporte`):**
       - Con rol **Finanzas / Dirección**, responde tanto la conciliación de `META-2026-11` / `BILL-01507` como el diagnóstico de política y causas raíz por SKU.
       - Con rol **Soporte**, responde consultas de estado de pedido/envío/reembolso, cumplimiento de SLA (`SHOP-MX` estándar `4–8 d` / pico avisado hasta `10 d`), aplicabilidad de política de devolución y contexto de tickets/reseñas —**sin redactar/enviar respuestas automáticas** y **bloqueando** cualquier consulta sobre `COGS`, contribución, QuickBooks o facturas de proveedor.
     - **`EvaluationGate`:** valida el cuadre exacto de `USD 3,371.14` (`USD 1,348.70` + `USD 2,022.44`), la separación y evaluación contra política de los dos fletes de `USD 7.35` al corte `18:30 UTC` (sin filtrarlos a las `14:00`), la trazabilidad de tickets/reseñas por variante y el bloqueo de datos financieros cuando consulta el rol `Soporte`.
