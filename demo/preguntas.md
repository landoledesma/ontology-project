# Preguntas y casos de prueba para el POC de Ecommerce Ontology

Taller Brumaveta es una marca ficticia que vende desde una tienda Shopify y en Amazon a clientes de Estados Unidos y México. Este documento reúne en un solo lugar las **16 preguntas de negocio de la demo** (que amplían las 10 preguntas iniciales de [vision-command-center.md](./vision-command-center.md)) y los **8 casos de prueba con resultado esperado** para evaluar y aceptar la implementación.

Los cortes del demo corresponden al **23 de noviembre de 2026 a las 14:00 y 18:30 UTC**. El analista debe mostrar periodo, moneda, fuentes, fecha de actualización y los supuestos que utilice. Los resultados exactos para verificación automática están en `expected.json`, dentro de `dataset/brumaveta-raw.zip`.

---

## Parte 1 · Preguntas de negocio para la demo (16 preguntas)

### Dirección y resultados

1. **¿Qué cambió desde ayer y qué tres asuntos requieren mi atención hoy?** Comparar ventas, contribución, disponibilidad y avance frente a metas con una referencia adecuada. Mostrar el impacto, las fuentes y su fecha de actualización.
2. **¿Por qué vendimos más y nos quedó menos dinero durante Buen Fin en México?** Comparar 2025 y 2026 con ventanas y madurez de devoluciones comparables. Desglosar la variación por canal, descuentos, mercancía, devoluciones, logística y publicidad.
3. **¿Cuál es nuestro producto estrella y dónde conviene seguir impulsándolo?** Comparar variantes por unidades, contribución y stock vendible en Shopify y Amazon, tanto en Estados Unidos como en México.
4. **¿Cómo vamos frente a las metas y qué decisiones requieren atención esta semana?** Preparar un informe breve con avances, desvíos, responsables, fuentes y fecha de revisión.

### Canales, marketing y clientes

5. **¿Qué nos deja más por la misma variante o una cesta comparable enviada a México, Shopify o Amazon.mx?** Comparar precio, envío cobrado, costo de envío o tarifa FBA, comisiones y devoluciones. Mostrar la mezcla de pedidos y el detalle disponible para cada ruta.
6. **¿Qué canal o campaña publicitaria se deterioró más y dónde conviene investigar?** Comparar Meta y Google por periodo y mercado con una definición y atribución explícitas. Mostrar qué proporción de pedidos está vinculada y distinguir el gasto de la factura que lo respalda.
7. **¿Qué devoluciones nos cuestan más, qué cargos violan nuestra política y qué producto conviene revisar primero?** Relacionar la variante, el pedido, el motivo disponible, el reembolso, el flete de devolución, el tránsito observado contra el SLA (`shipping_sla_policy.md`), la política de devoluciones (`return_and_refund_policy.md`), los avisos del 3PL y el destino de la unidad. Usar los tickets y temas de reseñas para explicar el *por qué* detrás de la cifra y habilitar consultas equivalentes de solo lectura para Soporte (sin exponer datos financieros).

### Inventario, promociones y caja

8. **¿Qué variantes podrían agotarse antes de recibir inventario y qué promoción queda expuesta?** Usar el ritmo observado, el stock por ubicación y las llegadas previstas. Comparar los dos cortes para la variante `V-001` y citar el aviso de cambio de entrega.
9. **Si impulsamos una pulsera en Amazon México, ¿qué disponibilidad quedaría para Amazon Estados Unidos?** Recorrer las publicaciones y su inventario compartido `FBA-US`. Mostrar cómo cambian la cobertura y la recomendación si se retrasa la reposición.
10. **¿Qué descuento, bundle o subsidio de envío podría ofrecer sin bajar del piso de contribución y cuántas unidades tendría que vender?** Comparar alternativas frente al escenario base, por canal y mercado, con costos, stock y supuestos de demanda explícitos.
11. **¿Qué inventario de baja rotación podríamos ofrecer para generar efectivo y cuándo entraría?** Revisar antigüedad, stock vendible, precios, costos, fechas estimadas de liquidación y vencimientos. Presentar el valor del inventario, la contribución y la caja estimada con sus respectivas referencias.
12. **¿Podemos cubrir los pagos próximos con el saldo disponible y las liquidaciones esperadas?** Revisar saldo, cuentas por pagar y fecha de abono esperada. Identificar si alguna factura vence antes de recibir una liquidación.

### Conciliación, auditoría 3PL y conversión (CRO)

13. **¿Por qué hay dos facturas del proveedor por USD 937.20 y cuál estaba pendiente en cada corte?** Relacionar la orden `PO-00663`, las recepciones `R-00706` y `R-00712`, sus facturas, la remisión y el pago.
14. **¿Cómo se compone la factura de publicidad de noviembre y a qué pedidos corresponden los fletes de devolución?** Conciliar `META-2026-11` con el gasto por cuenta y los tipos de cambio. Relacionar la factura de fletes con los pedidos Shopify y los reembolsos.
15. **¿Dónde nos cobró de más la bodega `3PL-US` en noviembre frente al tarifario contratado y cuánto podemos reclamar?** Cruzar `fulfillment/shipping_invoices`, `catalog/variant_mapping` (`weight_g`), el estado de pedidos Shopify y el tarifario contratado (`operations/3pl_rate_card` y `3pl_rate_card.md`) para detectar recargos indebidos de sobrepeso y cargos por preparación en pedidos cancelados.
16. **¿Por qué convierte mal en móvil nuestra tienda de EE. UU. (`SHOP-US`), qué cambio probar primero y qué complemento poscompra conviene ofrecer con `V-001`?** Cruzar `analytics/store_funnel_daily` (por producto y dispositivo) con `support/tickets`, devoluciones por talla (`size_fit`), canastas históricas de Shopify y márgenes reales.

Las recomendaciones de promociones, demanda y cobro son escenarios sujetos a los supuestos y a los datos disponibles. El análisis de cobertura se contempla dentro del Business Analyst. La construcción, validación y actualización automática de pronósticos pertenece a una etapa posterior.

---

## Parte 2 · Preguntas de prueba y casos de control (evaluación)

> **Nota para evaluación:** Estas son respuestas de control que el sistema debe reconstruir desde `raw/`, mostrando siempre el corte consultado y la evidencia disponible en ese instante. Para pruebas a ciegas, reserva esta sección y `expected.json` para el evaluador. Primero se cierra el caso 1 (Compras) y después se validan los casos 2 a 6 (Finanzas y Marketing).

### Caso 1 · Aceptación de Compras: disponibilidad para una promoción (`V-001`)
- **Pregunta de prueba:** ¿Qué cambió para la variante `V-001` entre el primer y el segundo corte? *(Control: ¿Alcanza el stock de la pulsera?)*
- **Resultado esperado (14:00 UTC):** En `FBA-US`, 141 unidades físicas menos 2 reservadas dejan **139 vendibles**. Con 47 unidades despachadas del 16 al 22 de noviembre (21 para Amazon US y 26 para MX; ritmo compartido 47 ÷ 7), la cobertura es de **20.70 días**. La orden `PO-DEMO-20261116` prevé 120 unidades para el **27 de noviembre**, cuando empieza la promoción `BF-2026-AMAZON` en EE. UU.
- **Resultado esperado (18:30 UTC):** Quedan **137 vendibles** (141 físicas menos 4 reservadas), cobertura de **20.40 días**, y la llegada pasa al **3 de diciembre**. Al ritmo observado las existencias cubren la espera hasta la nueva fecha, pero Compras debe valorar cuánto aceleraría los despachos la promoción. Debe citar la revisión de la orden y la página 1 de `supplier_eta_update.pdf` (conocido a las 16:00 UTC; solo puede aparecer en esta segunda ficha).
- **Error que detecta:** Duplicar FBA por marketplace, sumar la compra abierta al disponible o citar el aviso de las 16:00 en la respuesta de las 14:00.

### Caso 2 · Reembolso conocido después del primer corte
- **Pregunta de prueba:** ¿En qué corte se puede incluir el reembolso Shopify `81000004668` del pedido `61000044156`?
- **Resultado esperado:** Fue efectivo el **22 de noviembre a las 16:00 UTC**, se conoció el **23 de noviembre a las 16:15 UTC** y se carga en el corte de las **18:30 UTC**. Aparece una sola vez en las 18:30 y la ficha de las 14:00 conserva su resultado original después de recargar el delta.
- **Error que detecta:** Cambiar retroactivamente la respuesta de las 14:00 o sumar dos veces el reembolso al releer la cabecera del pedido.

### Caso 3 · Contribución en Buen Fin (México 2025 vs 2026)
- **Pregunta de prueba:** ¿Qué cambió en la contribución de México entre Buen Fin 2025 y 2026?
- **Resultado esperado:** Al comparar pedidos pagados del 13 al 17 de noviembre y madurar devoluciones hasta el 23 de noviembre a las 18:30 UTC de cada año, la contribución consolidada después de publicidad y recargos agregados pasa de **USD 22,971.34** (2025) a **USD 19,214.54** (2026). Reconstruir la cohorte 2025 con el historial mensual cargado, mostrar el desglose de `SHOP-MX` y `AMZ-MX-REMOTE` antes de costos agregados y presentar el recargo de USD 1,824 por separado.
- **Error que detecta:** Repartir el recargo agregado de USD 1,824 entre todas las líneas, descontar dos veces comisiones o no reconstruir la cohorte 2025 de forma comparable.

### Caso 4 · Vencimiento antes de una liquidación (caja)
- **Pregunta de prueba:** ¿Puede la próxima liquidación estimada de Amazon México cubrir el recargo de logística a tiempo?
- **Resultado esperado:** El recargo de `SHOP-MX` (`CARRIER-PEAK-DEMO`, USD 1,824) vence el **25 de noviembre** y la próxima liquidación de Amazon México se estima para el **27 de noviembre** (`settlement_estimates`). Para evaluar si hay caja suficiente hace falta contrastar el saldo conciliado disponible con todos los cobros y pagos del periodo hasta el vencimiento.
- **Error que detecta:** Tratar una liquidación estimada como depósito confirmado o deducir falta de caja solo por la diferencia de fechas sin revisar el saldo total.

### Caso 5 · Dos facturas con el mismo importe
- **Pregunta de prueba:** ¿Por qué hay dos facturas del proveedor por USD 937.20 y cuál queda pendiente en cada corte?
- **Resultado esperado:** La orden `PO-00663` tiene dos recepciones parciales de 66 unidades en `3PL-US`: `R-00706` y `R-00712`. Cada factura vale **USD 937.20** con folio y vencimiento propios. El saldo de `BILL-00712` pasa de **USD 937.20** (pendiente en el corte de las 14:00) a **0** (pagada en el corte de las 18:30). La cadena de evidencia enlaza la remisión (`supplier_split_delivery.pdf`), ambas facturas y el pago `BP-BILL-00712`.
- **Error que detecta:** Deduplicar facturas por importe o sobrescribir el saldo histórico al cargar el pago.

### Caso 6 · Publicidad, fletes de devolución y consulta de Soporte
- **Pregunta de prueba:** ¿Cómo se reconstruye el importe de Meta, qué representan los cargos de devolución y cuál cumple o requiere revisión frente a nuestra política? *(Control de Soporte en solo lectura: ¿qué estado tiene el pedido `61000044156` o `61000042265` frente a la política de devoluciones y SLA sin exponer costos ni facturas?)*
- **Resultado esperado:** La factura `META-2026-11` concilia **USD 3,371.14** con el gasto diario de las campañas en USD y MXN convertido al tipo de cambio del evento. El documento `CARRIER-2026-11-23-DELTA` respalda **dos fletes de devolución de USD 7.35** vinculados a sus pedidos Shopify (`61000044156` / `TKT-00188` y `61000042265` / `TKT-00184`), manteniendo separados flete de retorno, reembolso y reincorporación física. Al contrastar contra `return_and_refund_policy.md`, `shipping_sla_policy.md` y `email_3pl_return_inspection_delta.md`: `RET-81000004668` (`damaged`, `NO_RESTOCK`) es **esperado**, mientras que `RET-81000004472` (`reseller`, entregado en `5` días dentro del SLA estándar `SHOP-MX` de `4–8` días) queda marcado para **revisión de excepción**. Con rol **Soporte**, la consulta entrega estado de pedido, tránsito/SLA, ticket y política vigente, bloqueando `COGS`, margen y facturas de QuickBooks.
- **Error que detecta:** Sumar la factura de Meta al gasto diario que ya explica, sustituir un reembolso por su costo de transporte, ignorar la política de devoluciones/SLA o exponer cifras financieras al rol Soporte.

### Caso 7 · Auditoría de sobrecobros 3PL contra tarifario contratado (Reducir costos)
- **Pregunta de prueba:** Audita las facturas de `3PL-US` del 1 al 12 de noviembre en `SHOP-US` contra nuestro tarifario contratado (`operations/3pl_rate_card` y `3pl_rate_card.md`) y los pesos reales del catálogo. ¿Qué cargos son disputables y cuánto dinero podemos reclamar como crédito?
- **Resultado esperado:** En la ventana `2026-11-01` a `2026-11-12` existen **64 líneas disputables** por un total de **USD 258.60** (todas disponibles desde el corte de las 14:00 UTC y conciliadas en las facturas diarias `CARRIER-2026-11-xx` de QuickBooks):
  1. **58 recargos `oversize_weight_surcharge`** de **USD 4.20** (**USD 243.60**) en envíos de `SHOP-US` que contienen *Collar Albor* (`P-02`: `V-005`–`V-008`), cuyo peso real máximo por pedido es **167 g** (muy debajo del umbral contractual de **300 g**).
  2. **6 cargos `cancelled_order_pick_fee`** de **USD 2.50** (**USD 15.00**) en pedidos cancelados antes de despacho (`status = cancelled`, sin `shipment_id`), cuando el contrato fija **USD 0.00**.
- **Error que detecta:** Aceptar la factura del 3PL sin cruzar peso real del catálogo, mezclar cargos de pedidos cancelados con envíos reales o reportar falsos positivos fuera del incumplimiento contractual.

### Caso 8 · Fricción móvil en tienda (CRO) y oferta poscompra sobre `Pulsera Órbita` (Vender más)
- **Pregunta de prueba:** ¿Por qué convierte mal en móvil la tienda de EE. UU. (`SHOP-US`) en los últimos 30 días (`2026-10-25` a `2026-11-23`), qué evidencia de soporte/devoluciones respalda la hipótesis y qué complemento poscompra propondrías para `Pulsera Órbita (V-001)`?
- **Resultado esperado:** En `analytics/store_funnel_daily`, *Pulsera Órbita* (`P-01`: `V-001`–`V-004`) recibe **19,324 vistas en móvil**, pero su paso **Ficha → Carrito (`pdp_to_atc`) cae a 3.35%** (**648** agregados, conversión total **0.68%**), frente a **11.00%** en escritorio (**5,319** vistas → **585** al carrito, conversión **3.52%**) y **8.55%** en móvil para los productos pares (`P-02`–`P-04`). El checkout móvil no está roto; la fricción está concentrada antes del carrito y coincide con **97 devoluciones históricas por talla/ajuste (`size_fit`)** de `P-01` en `SHOP-US` (respaldadas en `support/tickets`). Como complemento poscompra de otro producto para subir la ganancia por pedido en la misma caja, el principal par histórico con `V-001` en Shopify es **`Collar Albor — Plata / S` (`V-005`)** en **175 pedidos compartidos** (sujeto a prueba A/B midiendo ganancia libre por sesión/pedido elegible).
- **Error que detecta:** Recomendar cambios en el checkout cuando el cuello está en `Ficha → Carrito`, ignorar la evidencia de `size_fit` en tickets/devoluciones o prometer porcentajes mágicos de venta sin diseñar una prueba controlada.

### Métricas SQL de referencia que deben reproducirse
- **Cobertura de inventario en días:** vendibles al corte ÷ despachos diarios medios de los 7 días UTC completos previos (incluidos días sin despachos) por variante y grupo físico. Para `V-001` en `FBA-US`: **20.70 días** (14:00 UTC) y **20.40 días** (18:30 UTC). Con ritmo cero devolver «sin ritmo observable».
- **Contribución de Buen Fin en USD:** por ruta, partir del neto de transacciones de la cohorte (ya incorpora comisiones y reembolsos), restar costo estándar de lo despachado y flete facturado, y recuperar costo de unidades reincorporadas. Al consolidar México, restar medios al FX diario y recargo agregado una sola vez, excluyendo importes cobrados por cuenta del comprador según la ruta (ver definición en `herramientas/operations_exports.py`).

---

## Parte 3 · Pregunta marco sobre intervención y medición

«¿Qué debería mejorar primero en mi tienda, qué cambio concreto puedo probar y cómo sabré si me dejó más dinero?»

1. **¿Dónde está la oportunidad?** Unir datos de la tienda, costos y, cuando corresponda, email o publicidad. Por ejemplo: un producto recibe visitas, pero muchos clientes preguntan por la talla antes de comprar.
2. **¿Qué creemos que está pasando?** Formular una hipótesis con evidencia: «La información de tallas podría estar generando dudas cerca del momento de compra».
3. **¿Qué vamos a cambiar?** Preparar una intervención concreta: una guía de talla más clara junto al botón de compra. El responsable del negocio revisa y aprueba el cambio.
4. **¿Cómo lo vamos a medir?** Cuando haya suficiente tráfico y se pueda asignar visitantes aleatoriamente, comparar la página actual con la nueva. Registrar exposición, compras, costos y devoluciones.
5. **¿Qué aprendimos y qué hacemos ahora?** Mantener, ajustar o retirar el cambio. Guardar la decisión, el resultado y sus límites para que el siguiente experimento aproveche lo aprendido.

> Nota de diseño: el modelo de lenguaje puede clarificar la pregunta y hacer rewriting antes de consultar la capa semántica y el grafo.
