# Casos de implementación del PoC (`Taller Brumaveta`)

Esta carpeta descompone la implementación del PoC por caso de negocio, siguiendo la misma estructura de capas de [steps.md](../steps.md):

1. **Bronze (Python):** lectura verificada contra `manifest.json` (SHA-256, tamaño, conteo) y captura de localizador exacto.
2. **Silver (Python + `dbt-duckdb` sobre Parquet + *Semantica* opcional):** limpieza, normalización de identidades, moneda/FX y bitemporalidad (`effective_at`, `known_at`, `extracted_at`).
3. **Gold (modelos `dbt-duckdb` y vistas SQL en DuckDB):** aritmética determinista y versionada al corte `T`.
4. **Ontología y evidencia (`RDFLib` + `pySHACL` + `PROV-O`):** construcción **incremental** del modelo de entidades y su cadena de evidencia verificable.
5. **Capa semántica y harness:** referenciada al documento central [harness.md](../harness.md), detallando solo lo que cada caso agrega al glosario, herramientas, permisos y `EvaluationGate`.

---

## Mapa de casos, cobertura y crecimiento incremental

Cada caso se apoya en los anteriores para no duplicar la ontología ni el harness:

| Documento | Caso / Ámbito | Qué construye por primera vez | Qué reutiliza / extiende | Preguntas de [preguntas.md](../../demo/preguntas.md) |
|---|---|---|---|---|
| [Caso 1 · V-001 Compras](./caso-01-v001-compras.md) | Caso de control 1 (`FBA-US` / `PO-DEMO-20261116`) | Pipeline base, **Ontología v1** (producto, variante, ruta, stock, promoción, orden, revisión ETA, correo operativo de proveedor, `PROV-O`) y **Harness base** | — | Preguntas 8 y 9 |
| [Caso 2 · Reembolso tardío](./caso-02-reembolso-tardio.md) | Caso de control 2 (`81000004668` / `61000044156`) | Bitemporalidad de pedidos/reembolsos Shopify y prueba de inmutabilidad entre cortes | Extiende Ontología v1 con `Pedido`, `LineaPedido`, `Reembolso`, `TransaccionPago`; referencia [harness.md](../harness.md) | Pregunta 1 (cambios al corte) y base de devoluciones |
| [Caso 3 · Buen Fin México](./caso-03-buen-fin-contribucion.md) | Caso de control 3 (`2025` vs `2026`, `SHOP-MX` y `AMZ-MX-REMOTE`) | Pedidos Amazon, pauta Meta/Google, FX diario, cargos de importación y recargo agregado de ruta + correo 3PL de recargo/SLA | Reutiliza variantes/rutas (C1) y pedidos/reembolsos (C2); conecta **Ventas/Promociones ↔ Marketing ↔ Costos agregados** | Preguntas 2, 3, 5 y 6 |
| [Caso 4 · Caja y vencimiento](./caso-04-caja-vencimiento-liquidacion.md) | Caso de control 4 (`BILL-01608` vs `amazon-mx`) | Contabilidad QuickBooks (`Checking`, `Clearing`, `Bills`, `Deposits`), liquidaciones y `settlement_estimates` | Reutiliza `RecargoRuta` (C3); agrega nodos financieros y control de acceso por rol en [harness.md](../harness.md) | Preguntas 4 y 12 |
| [Caso 5 · Facturas PO-00663](./caso-05-facturas-duplicadas-po00663.md) | Caso de control 5 (`R-00706` y `R-00712`, `USD 937.20`) | Regla anti-deduplicación por importe (*Semantica* / clave compuesta) y cadena documental de recepciones | Reutiliza `OrdenCompra`/`Variante` (C1) y `FacturaProveedor`/`PagoFactura` (C4); agrega `Recepcion` | Pregunta 13 |
| [Caso 6 · Meta, devoluciones y soporte](./caso-06-publicidad-fletes-devolucion.md) | Caso de control 6 (`META-2026-11`, `CARRIER-2026-11-23-DELTA` y lente de **Soporte**) | Conciliación factura de medios vs. gasto diario; separación de reembolso, flete y restock; **políticas de devolución/SLA**, correos 3PL, tickets y reseñas para explicar el *por qué* y habilitar consulta solo lectura para Soporte | Reutiliza `ObservacionGasto` (C3), `Reembolso`/`Movimiento` (C2) y `FacturaProveedor` (C4); comparte políticas/evidencia con el rol `Soporte` sin añadir un 2.º agente | Preguntas 6, 7 y 14 |
| [Caso 7 · V-076 envejecido](./caso-07-v076-stock-envejecido.md) | Ampliación #5 (`aged_variant` en `expected.json`) | Cálculo de antigüedad por inventario parado y uso del **Simulador de escenarios** con piso `24 %` | Reutiliza toda la ontología de inventario, rutas, promociones, política y caja (C1–C4) | Preguntas 10 y 11 |
| [Caso 8 · Auditoría sobrecobros 3PL](./caso-08-auditoria-sobrecobros-3pl.md) | Caso de control 7 (`three_pl_audit` en `expected.json` · **Reducir costos**) | Tarifario contractual `3PL-US` (`operations/3pl_rate_card`, `3pl_rate_card.md`) y auditoría de sobrepeso (`<= 300 g`) y cargos en pedidos cancelados (`64` líneas / `USD 258.60`) | Reutiliza catálogo `weight_g` (C1), pedidos/cancelados (C2), `shipping_invoices` (C3) y facturas `CARRIER-*` en QuickBooks (C4) | Pregunta 15 |
| [Caso 9 · Fricción móvil CRO y poscompra](./caso-09-friccion-movil-cro-poscompra.md) | Caso de control 8 (`mobile_cro_friction` en `expected.json` · **Vender más**) | Embudo diario por variante y dispositivo (`analytics/store_funnel_daily`) cruzado con devoluciones `size_fit` y afinidad de canasta poscompra (`V-001` → `V-005`) | Reutiliza catálogo/stock (C1), pedidos/devoluciones (C2), tickets/reseñas (C6) y simulador con piso `24 %` (C7) | Pregunta 16 |

> **Nota sobre alcance y Customer Support:** El PoC mantiene **9 casos de implementación** (que cubren los **8 casos de control** de `preguntas.md` más `V-076` envejecido) y **un solo especialista** (Business Analyst) —no automatiza respuestas de tickets ni ejecuta cambios automáticos en la tienda o con el 3PL—, pero incorpora la capa no estructurada real (**políticas operativas**, **tarifario 3PL**, **3 correos operativos de proveedor/3PL**, **tickets/reseñas** y **embudo web diario**) junto con un **rol `Soporte` de solo lectura** en el arnés. Así se prueban las tres palancas (mejorar márgenes, reducir costos y vender más) sobre una sola fuente de verdad.

---

## Cómo evoluciona la ontología entre casos

En lugar de crear un grafo aislado por caso, la ontología (`ontologia.ttl` y `restricciones.ttl`) crece por **dominios acumulativos** sobre el mismo archivo versionado, siempre validado con `pySHACL` antes de publicar cada corte en TriG:

```text
Caso 1 (v1 · Compras):
  Producto ─► Variante ─► Publicacion
                ▲  ▲
                │  └─ Promocion
                │
  Ruta ─► GrupoStock ◄─ ObservacionStock / MovimientoStock
                ▲
                └─ OrdenCompra ─► RevisionETA ─(PROV-O)─► Evidencia (CSV/PDF)

Caso 2 (+ Ventas y Reembolsos):
  Pedido ─► LineaPedido ─► Variante
    ├─► Envio ─► Ruta
    ├─► TransaccionPago
    └─► Reembolso ─► MovimientoStock (si hay restock)

Caso 3 (+ Marketing y Costos de Ruta):
  Campaña ─► ObservacionGasto (FX diario) ─► Variante / Promocion
  Ruta ◄─ RecargoRuta (período, sin pedido) ─(PROV-O)─► carrier_invoice.pdf
  Pedido ─► CargoImportacion (excluido de contribución vendedor)

Caso 4 (+ Finanzas y Tesorería):
  CuentaContable ◄─ Asiento / DepositoBancario ◄─ LiquidacionCanal
  FacturaProveedor ─► PagoFactura (LinkedTxn)
  CuentaCanal ─► EstimacionLiquidacion (previsión ≠ depósito)

Caso 5 (+ Recepciones de Compras):
  OrdenCompra ─► Recepcion ─► FacturaProveedor ─(PROV-O)─► remisión y facturas PDF

Caso 6 (+ Conciliación de Medios, Tríada de Devolución y Contexto de Soporte):
  FacturaProveedor ─► Campaña / ObservacionGasto (sin doble conteo)
  Reembolso ≠ CargoFleteRetorno (invoice_return_freight.pdf) ≠ MovimientoReincorporacion
  Pedido / Variante ─► TicketSoporte / TemaReseña
  CargoFleteRetorno / Envio ─► PoliticaOperativa (return_and_refund_policy.md · shipping_sla_policy.md)
  OrdenCompra / RecargoRuta / CargoFleteRetorno ◄─ CorreoOperativo (proveedor / 3PL · PROV-O)

Caso 7 (+ Política de Liquidación):
  Promocion / Simulacion ─► PoliticaComercial (promotion_policy.md · piso 24 %)

Caso 8 (+ Tarifario 3PL y Auditoría de Sobrecobros):
  DisputaCargo3PL ─► CargoTransporte / Pedido ─► Tarifario3PL (3pl_rate_card.md · <= 300 g / cancelados USD 0)

Caso 9 (+ Embudo Web y Experimentos CRO / Poscompra):
  ObservacionEmbudo (fecha × variante × dispositivo) ─► Variante
  HipotesisExperimento ─► ObservacionEmbudo / TicketSoporte / Variante (complemento poscompra)
```

---

## Documentos de referencia del proyecto

- Especificación compartida del arnés: [harness.md](../harness.md)
- Resumen original del primer tramo: [steps.md](../steps.md)
- Plan completo y contratos: [plan-company-brain.html](../../plan-company-brain.html) · [plan-poc.html](../../demo/plan-poc.html)
- Preguntas y controles: [preguntas.md](../../demo/preguntas.md) · [INVENTARIO.md](../../demo/INVENTARIO.md)
