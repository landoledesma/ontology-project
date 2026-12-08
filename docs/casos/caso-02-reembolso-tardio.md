# Caso 2 · Reembolso conocido después del primer corte (`81000004668`)

**Ámbito:** Caso de control 2 (`late_refund`) · Base temporal de la Pregunta 1 y devoluciones en [preguntas.md](../../demo/preguntas.md).  
**Objetivo:** Demostrar que un evento efectivo antes del primer corte (`22 nov 16:00 UTC`), pero conocido después (`23 nov 16:15 UTC`), **entra una sola vez** en el corte de las `18:30 UTC` y **no altera retrospectivamente** la respuesta ya emitida a las `14:00 UTC`.

> **Dependencias compartidas (reutilizadas):**
> - Pipeline base y regla de cortes de [Caso 1](./caso-01-v001-compras.md).
> - Extiende la ontología v1 (`ontologia.ttl` / `restricciones.ttl`) y conecta al [harness.md](../harness.md).

---

### Cifras y evidencia de control
- **Pedido:** `gid://shopify/Order/61000044156` (línea `gid://shopify/LineItem/71004415601`, variante `V-012` / *Aretes Niebla · Dorado / M*, destino `MX`).
- **Reembolso:** `gid://shopify/Refund/81000004668`, importe `1529.00 MXN` (`84.22 USD` en Shopify Payments), `restockType = "NO_RESTOCK"`.
- **Fechas:** `effective_at` (`createdAt`) = `2026-11-22T16:00:00Z`; `known_at` (`updatedAt` en delta) = `2026-11-23T16:15:00Z`; `extracted_at` = `2026-11-23T18:30:00Z`.
- **Error que detecta:** Cambiar retroactivamente la cifra de las `14:00 UTC` tras cargar el delta de las `18:30 UTC`, o sumar dos veces el reembolso al releer la cabecera actualizada del pedido.

---

## Pasos de implementación

1. **Bronze (tu código Python)**
   - **Qué haces:** Incorporas desde `manifest.json` los recursos transaccionales de Shopify y movimientos del `3PL-US`:
     - `shopify/orders_bulk/shopify-us/{2024-11..snapshot-2026-11-23T140000Z, delta-2026-11-23T183000Z}/data.jsonl`
     - `shopify/balance_transactions/shopify-us/{2024-11..snapshot-2026-11-23T140000Z, delta-2026-11-23T183000Z}/page-*.json`
     - `fulfillment/inventory_movements/3pl-us/.../data.csv`
   - **Localizadores:** Archivo + número de línea en `data.jsonl` (por ejemplo, línea `3397` en snapshot 14:00 vs. línea `52` en delta 18:30 para `#61000044156`), ruta JSON del nodo `ShopifyPaymentsBalanceTransaction` (`26000048576` en `page-0002.json` del delta) y fila CSV si existiera movimiento de retorno.
   - **Repos que entran:** Ninguno.

2. **Silver (tu SQL/Python + *Semantica* opcional)**
   - **Qué haces:**
     - Lees el JSONL de GraphQL Bulk separando nodos por tipo de GID (`Order` vs. `LineItem`) y uniendo `LineItem.__parentId` al pedido padre.
     - Desanidas `refunds[]` por `refund.id` y `refundLineItems.nodes[]` por `(refund_id, line_item_id)` conservando `createdAt` como `effective_at` y la fecha de extracción/actualización donde aparece por primera vez el reembolso como `known_at`.
     - Versionas la cabecera de cada pedido (`Order`) por corte (`extracted_at`): la versión de `14:00` muestra `displayFinancialStatus = "PAID"` y `refunds = []`; la versión de `18:30` muestra `"PARTIALLY_REFUNDED"` y `81000004668`.
     - Conservas los `balance_transactions` por `id` (`26000043653` `CHARGE` en 14:00 vs. `26000048576` `REFUND` de `-84.22 USD` en 18:30) y respetas `restockType = "NO_RESTOCK"` (no genera movimiento de entrada en `3PL-US`).
   - **Qué aplicas de *Semantica*:** Nada en Brumaveta (los GIDs de Shopify son deterministas). La clave única `(refund_id, line_item_id)` evita duplicación sin heurísticas difusas.

3. **Gold (tus modelos `dbt-duckdb` y vistas SQL en DuckDB)**
   - **Qué haces:**
     - Publicas `gold_pedidos_al_corte(T)` eligiendo exactamente una fila vigente por `order_id` (`known_at <= T AND extracted_at <= T` ordenando por versión más reciente).
     - Publicas `gold_reembolsos_al_corte(T)` y `gold_transacciones_pago_al_corte(T)` filtrando `known_at <= T AND extracted_at <= T` con deduplicación por `refund_id` / `balance_transaction_id`.
     - Verificas que, **después de cargar el delta de las `18:30 UTC`**, consultar ambos endpoints con `T = 2026-11-23T14:00:00Z` sigue excluyendo `81000004668`, mientras que `T = 2026-11-23T18:30:00Z` lo incluye una sola vez.
   - **Repos que entran:** Ninguno; toda la lógica bitemporal vive en SQL.

4. **Ontología y evidencia (`RDFLib` + `pySHACL` + *OntoBricks* y *TrustGraph*)**
   - **Qué reutiliza de Caso 1:** `of:Variante` (`V-012`), `of:Ruta` (`SHOP-MX`) y el mecanismo de grafos nombrados por corte en TriG (`bv:corte-20261123T1400Z` vs. `bv:corte-20261123T1830Z`).
   - **Qué nodos y relaciones agrega a `ontologia.ttl` y `restricciones.ttl`:**
     - **Nuevos nodos:** `of:Pedido`, `of:LineaPedido`, `of:Envio`, `of:TransaccionPago`, `of:Reembolso`.
     - **Relaciones:** `of:Pedido → of:tieneLinea → of:LineaPedido → of:refiereVariante → of:Variante`; `of:Pedido → of:usaRuta → of:Ruta`; `of:Pedido → of:tieneTransaccion → of:TransaccionPago`; `of:Pedido → of:tieneReembolso → of:Reembolso`.
     - **Validación SHACL:** Todo `of:Reembolso` en un grafo de corte `T` debe tener `of:fechaEfectiva`, `of:conocidaDesde <= T`, `of:tipoRestock` y `prov:wasDerivedFrom`.
   - **Evidencia `PROV-O`:** Enlaza `bv:refund-81000004668` solo en el grafo `bv:corte-20261123T1830Z` hacia la línea `52` de `raw/shopify/orders_bulk/shopify-us/delta-2026-11-23T183000Z/data.jsonl` y el nodo `26000048576` de `raw/shopify/balance_transactions/shopify-us/delta-2026-11-23T183000Z/page-0002.json`.

5. **Capa semántica y harness (referencia a [harness.md](../harness.md))**
   - Reutiliza el flujo de 5 pasos de [harness.md](../harness.md) y agrega:
     - **Glosario (*EvoOntology*):** `fecha_efectiva`, `fecha_conocimiento`, `reembolso_al_corte` y `estado_restock`.
     - **Herramientas tipadas:** consulta parametrizada por `order_id` / `refund_id` y `corte (T)` sobre las vistas SQL Gold y consulta SPARQL que verifique en qué grafo nombrado aparece `bv:refund-81000004668`.
     - **Skill:** *Auditoría temporal de evento tardío* (explica explícitamente la diferencia entre fecha efectiva `22 nov 16:00` y fecha de conocimiento `23 nov 16:15`).
     - **`EvaluationGate`:** prueba de no-regresión que ejecuta la carga completa incluyendo el delta `18:30`, consulta primero el corte `14:00` y luego el `18:30`, y verifica coincidencia exacta contra `expected.json -> cases.late_refund`.
