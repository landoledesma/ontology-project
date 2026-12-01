# Preguntas para el POC de Company Brain

Taller Brumaveta es una marca ficticia que vende desde una tienda Shopify y en Amazon a clientes de Estados Unidos y México. Estas preguntas orientan el desarrollo del Business Analyst y el recorrido por los datos, las definiciones compartidas, las relaciones del negocio y los documentos.

Los cortes del demo corresponden al 23 de noviembre de 2026 a las 14:00 y 18:30 UTC. El analista debe mostrar periodo, moneda, fuentes, fecha de actualización y los supuestos que utilice. Los resultados conocidos para comprobar la implementación están en `expected.json`, dentro del ZIP, para uso de evaluación.

## Dirección y resultados

1. **¿Qué cambió desde ayer y qué tres asuntos requieren mi atención hoy?** Comparar ventas, contribución, disponibilidad y avance frente a metas con una referencia adecuada. Mostrar el impacto, las fuentes y su fecha de actualización.
2. **¿Por qué vendimos más y nos quedó menos dinero durante Buen Fin en México?** Comparar 2025 y 2026 con ventanas y madurez de devoluciones comparables. Desglosar la variación por canal, descuentos, mercancía, devoluciones, logística y publicidad.
3. **¿Cuál es nuestro producto estrella y dónde conviene seguir impulsándolo?** Comparar variantes por unidades, contribución y stock vendible en Shopify y Amazon, tanto en Estados Unidos como en México.
4. **¿Cómo vamos frente a las metas y qué decisiones requieren atención esta semana?** Preparar un informe breve con avances, desvíos, responsables, fuentes y fecha de revisión.

## Canales, marketing y clientes

5. **¿Qué nos deja más por la misma variante o una cesta comparable enviada a México, Shopify o Amazon.mx?** Comparar precio, envío cobrado, costo de envío o tarifa FBA, comisiones y devoluciones. Mostrar la mezcla de pedidos y el detalle disponible para cada ruta.
6. **¿Qué canal o campaña publicitaria se deterioró más y dónde conviene investigar?** Comparar Meta y Google por periodo y mercado con una definición y atribución explícitas. Mostrar qué proporción de pedidos está vinculada y distinguir el gasto de la factura que lo respalda.
7. **¿Qué devoluciones nos cuestan más y qué producto conviene revisar primero?** Relacionar la variante, el pedido, el motivo disponible, el reembolso, el flete de devolución y el destino de la unidad. Usar los tickets y temas de reseñas como contexto cuando existan.

## Inventario, promociones y caja

8. **¿Qué variantes podrían agotarse antes de recibir inventario y qué promoción queda expuesta?** Usar el ritmo observado, el stock por ubicación y las llegadas previstas. Comparar los dos cortes para la variante `V-001` y citar el aviso de cambio de entrega.
9. **Si impulsamos una pulsera en Amazon México, ¿qué disponibilidad quedaría para Amazon Estados Unidos?** Recorrer las publicaciones y su inventario compartido `FBA-US`. Mostrar cómo cambian la cobertura y la recomendación si se retrasa la reposición.
10. **¿Qué descuento, bundle o subsidio de envío podría ofrecer sin bajar del piso de contribución y cuántas unidades tendría que vender?** Comparar alternativas frente al escenario base, por canal y mercado, con costos, stock y supuestos de demanda explícitos.
11. **¿Qué inventario de baja rotación podríamos ofrecer para generar efectivo y cuándo entraría?** Revisar antigüedad, stock vendible, precios, costos, fechas estimadas de liquidación y vencimientos. Presentar el valor del inventario, la contribución y la caja estimada con sus respectivas referencias.
12. **¿Podemos cubrir los pagos próximos con el saldo disponible y las liquidaciones esperadas?** Revisar saldo, cuentas por pagar y fecha de abono esperada. Identificar si alguna factura vence antes de recibir una liquidación.

## Conciliación y evidencia

13. **¿Por qué hay dos facturas del proveedor por USD 937.20 y cuál estaba pendiente en cada corte?** Relacionar la orden `PO-00663`, las recepciones `R-00706` y `R-00712`, sus facturas, la remisión y el pago.
14. **¿Cómo se compone la factura de publicidad de noviembre y a qué pedidos corresponden los fletes de devolución?** Conciliar `META-2026-11` con el gasto por cuenta y los tipos de cambio. Relacionar la factura de fletes con los pedidos Shopify y los reembolsos.

Las recomendaciones de promociones, demanda y cobro son escenarios sujetos a los supuestos y a los datos disponibles. El análisis de cobertura se contempla dentro del Business Analyst. La construcción, validación y actualización automática de pronósticos pertenece a una etapa posterior.

## Pregunta original sobre intervención y medición

«¿Qué debería mejorar primero en mi tienda, qué cambio concreto puedo probar y cómo sabré si me dejó más dinero?»

1. ¿Dónde está la oportunidad? Unir datos de la tienda, costos y, cuando corresponda, email o publicidad. Por ejemplo: un producto recibe visitas, pero muchos clientes preguntan por la talla antes de comprar.
2. ¿Qué creemos que está pasando? Formular una hipótesis con evidencia: «La información de tallas podría estar generando dudas cerca del momento de compra».
3. ¿Qué vamos a cambiar? Preparar una intervención concreta: una guía de talla más clara junto al botón de compra. El responsable del negocio revisa y aprueba el cambio.
4. ¿Cómo lo vamos a medir? Cuando haya suficiente tráfico y se pueda asignar visitantes aleatoriamente, comparar la página actual con la nueva. Registrar exposición, compras, costos y devoluciones.
5. ¿Qué aprendimos y qué hacemos ahora? Mantener, ajustar o retirar el cambio. Guardar la decisión, el resultado y sus límites para que el siguiente experimento aproveche lo aprendido.

la ia puede clarificar la pregunta y hacer rewriting
