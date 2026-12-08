# Caso 9 · Fricción móvil en tienda (CRO) y oferta poscompra (`P-01` / `V-001`)

**Ámbito:** Caso de control 8 de [preguntas.md](../../demo/preguntas.md) · Llave `mobile_cro_friction` en `expected.json` · Pregunta 16 de [preguntas.md](../../demo/preguntas.md) (Palanca: **Vender más**).  
**Objetivo:** Localizar con evidencia en qué producto, dispositivo y paso del embudo de Shopify EE. UU. (`SHOP-US`) se está perdiendo conversión; cruzar esa caída con los tickets de soporte y devoluciones por talla/ajuste (`size_fit`) para formular una hipótesis de prueba controlada; y proponer un complemento poscompra basado en afinidad real de canasta, margen y stock disponible.

> **Dependencias compartidas (reutilizadas):**
> - Catálogo, costos unitarios y stock vendible de [Caso 1](./caso-01-v001-compras.md).
> - Pedidos Shopify, líneas y devoluciones de [Caso 2](./caso-02-reembolso-tardio.md).
> - Tickets de soporte (`support/tickets`) y reseñas (`amazon/item_review_topics`) de [Caso 6](./caso-06-publicidad-fletes-devolucion.md).
> - Reglas de contribución (`promotion_policy.md`, piso `24 %`) y `ScenarioSimulator` de [Caso 7](./caso-07-v076-stock-envejecido.md) y [harness.md](../harness.md).

---

### Cifras y evidencia de control (`2026-10-25` a `2026-11-23` · `SHOP-US`)
- **Embudo diario por grupo y dispositivo (`analytics/store_funnel_daily`, `960` filas en `2` archivos CSV alineadas a compras pagadas de `SHOP-US`):**
  - **`P-01` (*Pulsera Órbita*, `V-001`–`V-004`) en móvil:** `19,324` vistas de ficha → `648` agregados al carrito (**`3.35 %`** `pdp_to_atc`) → `317` inicios de checkout → `131` compras (**`0.68 %`** conversión total).
  - **`P-01` (*Pulsera Órbita*) en escritorio:** `5,319` vistas → `585` al carrito (**`11.00 %`** `pdp_to_atc`) → `333` checkouts → `187` compras (**`3.52 %`** conversión total).
  - **Productos pares (`P-02`–`P-04`) en móvil:** `14,687` vistas → `1,256` al carrito (**`8.55 %`** `pdp_to_atc`) → `627` checkouts → `253` compras (**`1.72 %`** conversión total).
  - **Productos pares (`P-02`–`P-04`) en escritorio:** `5,406` vistas → `602` al carrito (**`11.14 %`** `pdp_to_atc`) → `454` checkouts → `94` compras (**`1.74 %`** conversión total).
- **Evidencia cualitativa y devoluciones (`SHOP-US`):**
  - El checkout móvil mantiene una conversión sana (`~48.9 %` de carrito a checkout y `~41.3 %` de checkout a compra); el cuello está concentrado antes del carrito (**Ficha → Carrito en móvil**).
  - En histórico de `SHOP-US`, `P-01` acumula **`97` devoluciones por talla/ajuste (`size_fit`)**, respaldadas por tickets en `support/tickets` (*«La talla no coincidió con el ajuste esperado.»*) y temas de reseñas (`Fit and sizing` en `V-002`).
- **Oportunidad poscompra por afinidad de canasta (Shopify pagados):**
  - El principal complemento de **otro producto** comprado junto con `Pulsera Órbita — Plata / S` (`V-001`) es **`Collar Albor — Plata / S` (`V-005`)**, presente en **`175` pedidos compartidos**, elegible para viajar en la misma caja sin costo adicional de envío ni adquisición.
- **Error que detecta:** Recomendar cambios en el checkout cuando la fuga está en `Ficha → Carrito`; proponer mejoras de página sin cruzar evidencia de `size_fit`; o prometer porcentajes garantizados de incremento en ventas en lugar de definir una prueba controlada midiendo **contribución por sesión / pedido elegible**.

---

## Pasos de implementación

1. **Bronze (tu código Python)**
   - **Qué haces:** Seleccionas en `manifest.json`:
     - `analytics/store_funnel_daily/shopify-us/{2026-10, snapshot-2026-11-23T140000Z}/data.csv`
     - `shopify/orders_bulk/shopify-us/.../data.jsonl` *(líneas de pedidos pagados para afinidad de canasta y reembolsos)*
     - `support/tickets/shopify-us/.../data.json` y `amazon/item_review_topics/amazon-us/.../*.json`
     - `catalog/variant_mapping/global/2024-11/data.csv` y `fulfillment/inventory_snapshots/3pl-us/.../data.csv` *(verificación de costo y stock de `V-005`)*
   - **Repos que entran:** Ninguno.

2. **Silver (Python + `dbt-duckdb` sobre Parquet + *Semantica* opcional)**
   - **Qué haces:**
     - Validas por fila de `store_funnel_daily` la monotonicidad del embudo (`pdp_views >= add_to_cart >= begin_checkout >= purchases >= 0`) y el corte `known_at <= T`.
     - Reconcilias `SUM(purchases)` diario por `(date, variant_id)` contra las compras pagadas de `SHOP-US` en `shopify/orders_bulk`.
     - Construyes la tabla de pares co-comprados por `order_id` (`variant_a`, `variant_b`, `mismo_producto`) filtrando pedidos pagados de Shopify y cruzando con stock vendible actual en `3PL-US`.
   - **Qué aplicas de *Semantica*:** Nada en Brumaveta; en clientes reales ayuda a agrupar motivos libres de soporte/reseñas bajo taxonomías de objeciones de compra.

3. **Gold (tus modelos `dbt-duckdb` y vistas SQL en DuckDB)**
   - **Qué haces:**
     - `gold_embudo_dispositivo_producto(ventana, route_id, T)`: calcula `pdp_to_atc_pct`, `atc_to_checkout_pct`, `checkout_to_purchase_pct` y `session_to_purchase_pct` por `product_id` y `device`, evidenciando la brecha móvil de `P-01` (`3.35 %` vs. `11.00 %` escritorio y `8.55 %` pares).
     - `gold_diagnostico_friccion_producto(product_id, route_id, T)`: cruza la brecha del embudo con el conteo de devoluciones y tickets por motivo (`97` devoluciones `size_fit` en `P-01` en `SHOP-US`).
     - `gold_afinidad_poscompra(variant_id, T)`: devuelve los mejores complementos de otro producto comprados con `V-001` ordenados por `pedidos_compartidos`, `stock_vendible_3pl` y margen incremental estimado (`V-005` *Collar Albor* en `175` pedidos).
   - **Repos que entran:** Ninguno.

4. **Ontología y evidencia (`RDFLib` + `pySHACL` + *OntoBricks* y *TrustGraph*)**
   - **Qué reutiliza de Casos 1, 2, 6 y 7:** `of:Producto`, `of:Variante`, `of:Pedido`, `of:Reembolso`, `of:TicketSoporte`, `of:TemaReseña`, `of:GrupoStock` y `of:PoliticaComercial`.
   - **Qué nodos y relaciones agrega a `ontologia.ttl` y `restricciones.ttl`:**
     - **Nuevos nodos:** `of:ObservacionEmbudo` (grano `fecha × variante × dispositivo`), `of:HipotesisExperimento` (tipo `CRO` o `Poscompra`, métrica objetivo, muestra mínima y estado `propuesta` / `aprobada` / `medida`).
     - **Relaciones:** `of:ObservacionEmbudo → of:mideVariante → of:Variante`, `of:HipotesisExperimento → of:respaldadaPor → of:ObservacionEmbudo / of:TicketSoporte / of:Pedido`, `of:HipotesisExperimento → of:proponeComplemento → of:Variante`.
     - **Validación SHACL:** Toda `of:HipotesisExperimento` exige una métrica primaria de contribución (`contribución por sesión elegible` o `contribución por pedido elegible`), evidencia `prov:wasDerivedFrom` y bandera explícita de que requiere aprobación humana y grupo de control antes de atribuir impacto económico.
   - **Evidencia `PROV-O`:** Enlaza el diagnóstico a `analytics/store_funnel_daily`, las `97` devoluciones `size_fit` en `shopify/orders_bulk`, los tickets en `support/tickets` y los `175` pedidos compartidos `V-001` + `V-005`.

5. **Capa semántica y harness (referencia a [harness.md](../harness.md))**
   - Reutiliza [harness.md](../harness.md) sin añadir un segundo agente y agrega:
     - **Glosario (*EvoOntology*):** `tasa_ficha_a_carrito`, `brecha_movil_escritorio`, `devoluciones_talla_ruta`, `afinidad_canasta_cruzada` y `contribucion_por_sesion_elegible`.
     - **Herramientas tipadas:** `gold_embudo_dispositivo_producto`, `gold_diagnostico_friccion_producto`, `gold_afinidad_poscompra` y `ScenarioSimulator` para estimar el potencial de un upsell de `V-005` sin costo extra de envío (etiquetado siempre como proyección sujeta a prueba).
     - **Compuerta de rol:** **Marketing** puede consultar tasas del embudo, objeciones de tickets y afinidad de canasta (sin ver `COGS` ni márgenes unitarios); **Dirección / Finanzas** accede además a la simulación de contribución neta y verificación del piso `24 %`.
     - **`EvaluationGate`:** valida contra `expected.json -> cases.mobile_cro_friction` los tasas exactas de `P-01` móvil (`3.35 %` / `0.68 %`) vs. escritorio (`11.00 %` / `3.52 %`) y pares móvil (`8.55 %` / `1.72 %`), las `97` devoluciones `size_fit` en `SHOP-US` y el par `V-001` → `V-005` (`175` pedidos).
