# POC de Ecommerce Ontology · Taller Brumaveta

Taller Brumaveta es una marca ficticia de joyería creada para el POC de CEO Command Center. Las empresas, transacciones, identificadores de vendedor, clientes, proveedores, tarifas, tipos de cambio, texto y documentos son sintéticos. Una misma operación genera los pedidos, el consumo de stock, los reembolsos, los costos, los cobros y la contabilidad de esta muestra.

## Estructura y punto de entrada

```text
demo/
├── README.md
├── INVENTARIO.md
├── preguntas.md
├── vision-command-center.md
├── plan-poc.html
├── dataset/
│   └── brumaveta-raw.zip
├── documentos/
│   └── siete PDF de consulta
└── herramientas/
    ├── generate.py
    ├── verify_dataset.py
    └── módulos de simulación y exportación
```

- **Para procesar el dataset**, usa [dataset/brumaveta-raw.zip](./dataset/brumaveta-raw.zip). Contiene **raw/** con los datos y documentos que se procesan, **manifest.json** para planificar y verificar cada carga y **expected.json** para las pruebas.
- **Para revisar las fuentes**, consulta el [inventario](./INVENTARIO.md). La carpeta [documentos](./documentos/) contiene copias de consulta de los siete PDF que ya vienen en **raw/**.
- **Para construir el POC**, abre el [plan en HTML](./plan-poc.html) en un navegador. Describe el orden de implementación y las pruebas de aceptación.
- **Para definir las respuestas del analista y revisar los casos de prueba**, consulta [preguntas.md](./preguntas.md) (16 preguntas de negocio + 8 casos de control con resultado esperado) y el [planteamiento del Command Center](./vision-command-center.md).

Hay historia desde el **1 de noviembre de 2024** y dos cortes de demostración el **23 de noviembre de 2026**, a las **14:00 y 18:30 UTC**. El histórico se agrupa por mes de extracción. Los dos cortes finales representan lo disponible a cada hora. Black Friday 2026 entra como promoción planificada después del corte. Hay ventas observadas en temporadas previas y en Buen Fin 2026.

## Fuentes y claves

| Prefijo en raw/ | Formato y grano | Claves y uso |
|---|---|---|
| **shopify/** | JSONL GraphQL Bulk para productos, pedidos, líneas, reembolsos y fulfillment. JSON de Shopify Payments para transacciones y liquidaciones. | GID de pedido y variante. En JSONL, **__parentId** identifica el nodo padre. Las transacciones de pagos vinculan pedido y liquidación cuando se conoce. |
| **amazon/** | JSON de pedidos y finanzas. TSV de liquidaciones V2, despachos, devoluciones, elegibilidad y archivo de snapshots FBA por día. Una muestra de temas de reseñas de EE. UU. en JSON. | Marketplace, Amazon Order ID, order item ID, seller SKU, ASIN y FNSKU. El mismo grupo **FBA-US** surte Amazon.com y Amazon.com.mx. Las marcas de tiempo de la copia histórica FBA se agregan al recolectar. |
| **quickbooks/** | JSON de Account, Bill, BillPayment, Deposit, JournalEntry, ProfitAndLoss y BalanceSheet. | Moneda contable USD. El asiento de venta registra la cuenta puente del canal. El depósito liquida esa cuenta y entra a banco. Los reportes se reconstruyen con los asientos y movimientos disponibles en el corte. |
| **meta_ads/** y **google_ads/** | JSON de respuestas de reporte a nivel campaña por día y cuenta. | **campaign_id** conecta con el registro de campañas. Las compras reportadas por medios usan la atribución sintética de su plataforma. Shopify aporta UTMs donde existen en la muestra. |
| **catalog/** | CSV maestro de variantes. | Traduce Shopify Variant GID y seller SKU/ASIN/FNSKU a **variant_id**. Incluye costo estándar, peso y elegibilidad para Amazon México. |
| **fulfillment/** | CSV de movimientos, snapshots 3PL, envíos, cargos de paquetería, recargo agregado y cargos de importación simulados. | **shipment_id** conecta el envío con el pedido, la ruta y el grupo de stock. **order_id** enlaza los costos de paquetería cuando hay detalle. El recargo agregado se conserva al nivel disponible. |
| **operations/** | CSV de rutas, tarifario 3PL (`3pl_rate_card`), compras, recepciones, promociones, tipos de cambio, metas, mapeo de campañas y liquidaciones esperadas. PDF de compras, logística y publicidad, además de políticas operativas, tarifario 3PL y correos operativos en Markdown. | **purchase_order_id** une revisiones de entrega, recepciones y documentos de proveedor. **document_ref** en el manifiesto enlaza cada factura PDF con su referencia en QuickBooks. Las políticas de promociones, devoluciones, SLA y tarifario 3PL junto con los correos de proveedor/3PL sirven al Business Analyst y al rol de consulta de Soporte. |
| **analytics/** | CSV diario del embudo de tienda Shopify EE. UU. (`store_funnel_daily`) por variante (`V-001`–`V-016`) y dispositivo (`mobile`/`desktop`). | **variant_id** y **product_id** enlazan visitas a ficha, carrito, checkout y compras reales de `SHOP-US` para diagnóstico de fricción móvil (CRO) junto con tickets y devoluciones. |
| **crm/** y **support/** | CSV de segmentos comerciales y JSON de una muestra de tickets. | **order_id** y, en tickets donde aplica, el ID de línea. Los revendedores identificados usan una cuenta comercial ficticia. Los tickets son extractos de soporte vinculados. Los temas de reseñas se vinculan por ASIN. |

Los contratos imitan extractos seleccionados de las fuentes. Los campos y reportes internos están identificados en el manifiesto. Las tarifas de importación, calendarios de liquidación y tipos de cambio son supuestos del escenario. Los importes con sufijo **_minor** se expresan en unidades mínimas de la moneda indicada. Los de sufijo **_usd_cents** son centavos de USD. Los objetos nativos que usan decimales siguen el formato de su familia de API.

## Cómo cargarlo

Requiere Python 3.11 o posterior para la verificación. Desde `demo`, elige una carpeta de extracción nueva.

```powershell
python -B .\herramientas\verify_dataset.py .\dataset\brumaveta-raw.zip
Expand-Archive -LiteralPath .\dataset\brumaveta-raw.zip -DestinationPath .\bucket-local
```

| Extraído del ZIP | Qué hacer |
|---|---|
| `raw/` | Es la entrada del POC. Si usas un bucket, conserva el prefijo `raw/` y las rutas que siguen. |
| `manifest.json` | Registra origen, cuenta, recurso, contrato, corte de extracción, tamaño, conteo y SHA-256. Úsalo para seleccionar y verificar los archivos de cada corte. |
| `expected.json` | Consérvalo con las pruebas. Contiene conteos y resultados comprobables que se comparan con las salidas del analista. |

Avanza por **extracted_at** del manifiesto y usa únicamente los archivos disponibles al corte consultado. Usa el identificador de origen para actualizar versiones de pedidos, transacciones, envíos, facturas y órdenes de compra. Distingue **fecha efectiva**, **fecha de conocimiento** y **fecha de extracción**. En Amazon, filtra por marketplace de venta y usa la ubicación del envío para sumar existencias. Para consolidar en USD aplica el tipo de cambio del evento según corresponda a venta, reembolso o liquidación. Mantén los impuestos y cargos que paga el comprador por fuera de la contribución del vendedor, según el registro de la ruta.

## Primer caso de Compras

Empieza por la pregunta 8 del taller. Para la variante **V-001**, reconstruye el stock vendible de **FBA-US**, los despachos a ambos mercados y la llegada prevista de la orden **PO-DEMO-20261116**. Entrega a Compras una ficha a las 14:00 y otra a las 18:30 UTC del 23 de noviembre. El aviso del proveedor puede respaldar el cambio de fecha en el segundo corte. El plan detalla las fuentes y cómo contrastar las fichas con DuckDB (sobre Parquet) y el grafo. [Plan del POC](./plan-poc.html#etapas) · [Preguntas de negocio](./preguntas.md)

## Ampliación después de validar Compras

1. **Comparar México por ruta.** Usa las líneas de Buen Fin para reconstruir ventas por promoción y contribución por canal. Añade logística, comisiones, devoluciones y cobertura de medios al nivel en que se observan. Conserva la madurez de devoluciones visible al comparar temporadas.
2. **Repetir el análisis financiero a las dos horas de corte.** En el segundo corte llegan un reembolso de un pedido anterior y un recargo de logística. Comprobar que el resultado de las 14:00 siga siendo reproducible tras la carga del delta.
3. **Cruzar margen con caja.** Une depósitos, transacciones en tránsito y facturas por vencer. El recargo de logística vence el 25 de noviembre. La fecha estimada de una liquidación pendiente de Amazon México se encuentra en **settlement_estimates**. Usa el saldo al corte para evaluar si el vencimiento es factible.
4. **Conciliar facturas y documentos de proveedor.** Cruza la orden **PO-00663**, la remisión y las dos recepciones. Ambas facturas son de USD 937.20 y tienen folios y vencimientos distintos. Consulta el saldo de la segunda al primer y segundo corte. Reconcilia el total en USD de **META-2026-11** con el detalle de las campañas en USD y MXN. Usa los folios de la factura de fletes para distinguir esos cargos de los reembolsos a clientes.
5. **Formular una oferta para stock envejecido.** La variante **V-076** tiene historial de recepción y baja rotación. Usa los movimientos de stock, el precio y la contribución por ruta para simular qué pasaría al ajustar precio, descuento o costo de envío.

El ZIP entregado usa la semilla **481126**. Los cinco documentos de referencia añadidos corresponden a las órdenes, recepciones e importes de esa semilla. Las compilaciones con otra semilla incluyen los dos PDF del escenario fijo.

## Regenerar y verificar

El generador escribe el ZIP en `dataset/`. Desde `demo`, usa `--replace` cuando quieras actualizar el archivo existente.

```powershell
python -B .\herramientas\generate.py --replace
python -B .\herramientas\verify_dataset.py .\dataset\brumaveta-raw.zip
```

El validador acepta el ZIP o un directorio. Revisa los hashes y los conteos, las relaciones entre catálogo, pedidos, devoluciones y envíos, las existencias de ambos almacenes contra sus movimientos, la revisión del ETA por corte y los asientos, balances y depósitos de QuickBooks.

[GraphQL Bulk de Shopify](https://shopify.dev/docs/apps/build/apis/graphql-admin/bulk-operations/queries) · [Shopify Payments](https://shopify.dev/docs/api/admin-graphql/latest/objects/ShopifyPaymentsBalanceTransaction) · [Amazon Orders](https://developer-docs.amazon.com/sp-api/reference/searchorders) · [Liquidaciones de Amazon](https://developer-docs.amazon.com/sp-api/docs/report-type-values-settlement) · [Informes FBA](https://developer-docs.amazon.com/sp-api/docs/report-type-values-fba) · [Reportes de QuickBooks](https://static.developer.intuit.com/output_html/qbo/docs/workflows/run-reports.html) · [Meta Insights](https://developers.facebook.com/docs/graph-api/reference/adaccount/insights) · [Google Ads REST](https://developers.google.com/google-ads/api/rest/common/search)
