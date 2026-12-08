# Inventario del dataset de Ecommerce Ontology · Taller Brumaveta

[brumaveta-raw.zip](./dataset/brumaveta-raw.zip) reúne los extractos sintéticos de la marca para Estados Unidos y México. Hay datos desde el 1 de noviembre de 2024 y dos cortes finales el 23 de noviembre de 2026, a las 14:00 y 18:30 UTC. Las cifras de esta página cuentan **archivos**, incluidas páginas de API y versiones de exportación.

## Cantidad por formato

| Formato | Archivos en `raw/` | Fuentes y uso |
|---|---:|---|
| PDF | 7 | Facturas de mercancía, transporte y publicidad. Aviso y remisión de proveedor. |
| JSON | 1,148 | Pedidos y finanzas de Amazon, pagos de Shopify, contabilidad, marketing y tickets. |
| JSONL | 27 | Exportaciones GraphQL Bulk de Shopify. |
| TSV | 180 | Reportes planos de Amazon y FBA. |
| CSV | 272 | Catálogo, CRM, logística, inventario, compras, tarifario 3PL, embudo de tienda y planeación interna. |
| Markdown | 7 | Políticas comerciales/operativas (promociones, devoluciones, SLA, tarifario 3PL) y correos operativos de proveedor/3PL. |
| **Total en `raw/`** | **1,641** | Entradas de datos y documentos de la operación. |

El ZIP también contiene **`manifest.json`** y **`expected.json`**, dos archivos de control fuera de `raw/`. Con ellos, el ZIP tiene **1,643 archivos**, de los cuales **1,150 son JSON**. El manifiesto enumera cada ruta exacta, su cuenta, su fecha de extracción y su hash. El archivo de resultados esperados está reservado para verificar el POC.

Las rutas abreviadas de las tablas empiezan debajo de `raw/`. La estructura completa es `raw/<fuente>/<recurso>/<cuenta>/<lote>/<archivo>`. El lote distingue el mes histórico de los dos cortes finales.

## PDF · 7 archivos

Dentro del ZIP, los PDF están en `raw/operations/documents/global/`. Se distribuyen en el lote histórico de octubre de 2026, el primer corte del 23 de noviembre y el segundo corte del mismo día. La carpeta [documentos](./documentos/) contiene las copias locales y sus fichas.

| Archivo | Área | Lote | Qué representa y con qué se relaciona |
|---|---|---|---|
| [invoice_inventory_receipt_1.pdf](./documentos/invoice_inventory_receipt_1.md) | Compras y finanzas | Octubre | Primera entrega de la orden `PO-00663`. Vincula la recepción `R-00706` con la factura de USD 937.20. |
| [invoice_inventory_receipt_2.pdf](./documentos/invoice_inventory_receipt_2.md) | Compras y finanzas | Octubre | Segunda entrega de la misma orden. Vincula `R-00712` con otra factura de USD 937.20 y un vencimiento distinto. |
| [supplier_split_delivery.pdf](./documentos/supplier_split_delivery.md) | Compras e inventario 3PL | Octubre | Remisión de proveedor que relaciona las dos entregas de 66 unidades con la orden de 132 unidades para `3PL-US`. |
| [invoice_meta_ads.pdf](./documentos/invoice_meta_ads.md) | Publicidad y finanzas | Primer corte | Consolida el gasto en USD y MXN bajo la referencia `META-2026-11` y permite conciliarlo con la factura de USD 3,371.14 en QuickBooks. |
| [supplier_eta_update.pdf](./documentos/supplier_eta_update.md) | Compras e inventario FBA | Segundo corte | Aviso para la orden `PO-DEMO-20261116` y la variante `V-001`. Mueve la fecha estimada del 27 de noviembre al 3 de diciembre para 120 unidades destinadas a `FBA-US`. |
| [invoice_return_freight.pdf](./documentos/invoice_return_freight.md) | Logística de devoluciones y finanzas | Segundo corte | Dos fletes de devolución de USD 7.35 cada uno, ligados a pedidos de Shopify. La referencia contable es `CARRIER-2026-11-23-DELTA`. |
| [carrier_invoice.pdf](./documentos/carrier_invoice.md) | Logística Shopify México y finanzas | Segundo corte | Recargo agregado de **USD 1,824** para `SHOP-MX` durante Buen Fin. Vence el 25 de noviembre y usa la referencia `CARRIER-PEAK-DEMO`. |

## JSON · 1,147 archivos raw

| Fuente y recurso | Archivos | Qué representa |
|---|---:|---|
| `amazon/search_orders` | 209 | Páginas de pedidos y partidas de Amazon EE. UU. y México, por marketplace. |
| `amazon/financial_transactions` | 248 | Movimientos financieros de Amazon, incluidos cargos, comisiones, devoluciones y vínculos de liquidación. |
| `amazon/item_review_topics` | 3 | Muestras de temas de reseñas de Amazon EE. UU. vinculadas por ASIN. |
| `shopify/balance_transactions` | 379 | Transacciones de Shopify Payments con bruto, comisión, neto y asociación a pedido o liquidación cuando existe. |
| `shopify/payouts` | 26 | Liquidaciones de Shopify Payments. |
| `quickbooks/accounts` | 1 | Catálogo de cuentas contables de la operación simulada. |
| `quickbooks/bills` | 26 | Facturas de proveedores y sus actualizaciones. |
| `quickbooks/bill_payments` | 26 | Pagos de facturas a proveedores. |
| `quickbooks/deposits` | 26 | Depósitos bancarios conciliables con liquidaciones de Shopify y Amazon. |
| `quickbooks/journal_entries` | 26 | Asientos de apertura y actividad contable por lote. |
| `quickbooks/balance_sheet` | 26 | Balances contables por periodo y al corte. |
| `quickbooks/profit_and_loss` | 26 | Reportes de pérdidas y ganancias por periodo y al corte. |
| `meta_ads/campaign_insights` | 50 | Marketing de Meta por cuenta y día, con gasto y resultados reportados por la plataforma. |
| `google_ads/campaign_metrics` | 50 | Marketing de Google Ads por cuenta y día, con gasto y métricas de campañas. |
| `support/tickets` | 26 | Muestra de atención al cliente para pedidos Shopify (188 tickets, incluidos los 2 del delta), vinculada a pedidos y partidas. |

## JSONL · 27 archivos

| Fuente y recurso | Archivos | Qué representa |
|---|---:|---|
| `shopify/products_bulk` | 1 | Catálogo de productos y variantes Shopify con identificadores GraphQL. |
| `shopify/orders_bulk` | 26 | Pedidos de la misma tienda para ambos destinos, con partidas, descuentos, reembolsos y cumplimiento según el corte. |

## TSV · 180 archivos

| Fuente y recurso | Archivos | Qué representa |
|---|---:|---|
| `amazon/fba_customer_shipments` | 52 | Despachos FBA a clientes de Amazon EE. UU. y México. |
| `amazon/fba_inventory_daily` | 26 | Cortes diarios del inventario FBA compartido ubicado en EE. UU. |
| `amazon/fba_returns` | 51 | Devoluciones FBA, con referencia a pedido, motivo y disposición de la unidad. |
| `amazon/remote_fulfillment_eligibility` | 1 | Publicaciones y elegibilidad para surtir ventas de Amazon México desde EE. UU. |
| `amazon/settlement_v2` | 50 | Detalle de las liquidaciones por marketplace, con conceptos e importes. |

## CSV · 272 archivos

| Fuente y recurso | Archivos | Qué representa |
|---|---:|---|
| `analytics/store_funnel_daily` | 2 | Embudo diario de tienda Shopify EE. UU. (`pdp_views → add_to_cart → begin_checkout → purchases`) por variante (`V-001`–`V-016`) y dispositivo (`mobile`/`desktop`) del 25 oct al 23 nov 2026, alineado con pedidos pagados de `SHOP-US`. |
| `catalog/variant_mapping` | 1 | Identidad de cada variante entre Shopify, Amazon y catálogo interno. |
| `crm/order_segments` | 26 | Segmentación comercial de pedidos Shopify, incluidos revendedores confirmados. |
| `fulfillment/carrier_surcharges` | 1 | Recargo agregado de la paquetería para la ruta Shopify México. |
| `fulfillment/import_charges` | 26 | Cargos de importación simulados del lado del comprador en rutas transfronterizas. |
| `fulfillment/inventory_movements` | 52 | Movimientos físicos y reservas en ambos grupos de inventario, 3PL y FBA. |
| `fulfillment/inventory_snapshots` | 26 | Cortes de inventario vendible y comprometido del 3PL de EE. UU. |
| `fulfillment/shipments` | 26 | Registro interno de envíos por canal, origen, destino y ruta. |
| `fulfillment/shipping_invoices` | 26 | Importes de paquetería, devoluciones Shopify y líneas auditables de sobrecobro 3PL (`oversize_weight_surcharge`, `cancelled_order_pick_fee`) vinculados a sus pedidos. |
| `operations/3pl_rate_card` | 1 | Tarifario contractual de `3PL-US` por ruta, banda de peso (`<= 300 g` vs. `> 300 g`) y regla de USD 0 en pedidos cancelados. |
| `operations/campaign_product_mapping` | 1 | Relación de campañas de Meta o Google con productos y promociones. |
| `operations/fx` | 1 | Referencia sintética de tipos de cambio diarios USD a MXN. |
| `operations/promotions` | 5 | Calendario de promociones, descuentos, mercados y variantes elegibles. |
| `operations/purchase_orders` | 26 | Órdenes a proveedores y revisiones de sus fechas esperadas. |
| `operations/receipts` | 25 | Recepciones de mercancía vinculadas a órdenes de compra. |
| `operations/routes` | 1 | Canales, marketplaces, orígenes, destinos y grupos de inventario. |
| `operations/settlement_estimates` | 2 | Estimaciones de liquidaciones todavía pendientes en cada corte. |
| `operations/targets` | 24 | Metas de ventas, contribución y disponibilidad por periodo y mercado. |

## Markdown · 7 archivos raw

Todos los documentos Markdown viven en `raw/operations/documents/global/` respetando la disponibilidad por corte (`snapshot` 14:00 vs. `delta` 18:30 UTC):

| Archivo | Lote | Qué representa y con qué se relaciona |
|---|---|---|
| `promotion_policy.md` | Primer corte | Política comercial con piso de contribución del `24 %` y criterio para comparar promociones entre rutas. |
| `return_and_refund_policy.md` | Primer corte | Política operativa de devoluciones (ventana 30 días, absorción del flete de retorno `USD 7.35` según motivo/segmento y regla `NO_RESTOCK` para dañados), compartida entre Business Analyst y rol Soporte. |
| `shipping_sla_policy.md` | Primer corte | Ventanas comprometidas de tránsito por ruta (`SHOP-US`, `SHOP-MX`, `AMZ-US`, `AMZ-MX-REMOTE`), aranceles a cargo del comprador en MX y criterio de `late_delivery`. |
| `3pl_rate_card.md` | Primer corte | Contrato y tarifario de `3PL-US` (`SUP-3PL-US`): umbral estándar `<= 300 g`, recargo `+USD 4.20` únicamente por encima de 300 g y cargo `USD 0.00` para pedidos cancelados antes de despacho. |
| `email_supplier_v001_batch_terms.md` | Segundo corte | Correo operativo de `SUP-FILO` (`known_at 16:00 UTC`) acompañando `supplier_eta_update.pdf` de `PO-DEMO-20261116` y avisando MOQ de `150` uds y `+4 %` en costo para el siguiente lote de `V-001`. |
| `email_3pl_peak_surcharge_sla.md` | Segundo corte | Correo operativo de `SUP-3PL-US` (`known_at 16:30 UTC`) explicando `CARRIER-PEAK-DEMO` (`USD 1,824`) y el techo temporal de tránsito de `10` días en `SHOP-MX` para Finanzas y Soporte. |
| `email_3pl_return_inspection_delta.md` | Segundo corte | Correo operativo de inspección de devoluciones `3PL-US` (`known_at 16:28:04 UTC`) sobre `CARRIER-2026-11-23-DELTA` (`61000044156` dañado/`NO_RESTOCK` vs. `61000042265` `reseller` entregado en 5 días y reincorporado en `MV-0137626`). |

## Archivos para usar la entrega

| Tipo | Archivos | Para qué sirven |
|---|---:|---|
| ZIP | 1 | [brumaveta-raw.zip](./dataset/brumaveta-raw.zip) contiene `raw/`, el manifiesto y los casos de evaluación. |
| Markdown | 2 | Este inventario y el [README](./README.md), con la guía de carga y las claves de negocio. |
| HTML | 1 | [Plan del POC](./plan-poc.html) con los pasos de implementación y las pruebas de aceptación. |
| Python | 7 | [Generador](./herramientas/generate.py), [validador](./herramientas/verify_dataset.py) y cinco módulos de simulación y exportación en `herramientas/`. |
| PDF | 7 | Copias de consulta en [documentos](./documentos/) de los archivos incluidos en `raw/`. |
