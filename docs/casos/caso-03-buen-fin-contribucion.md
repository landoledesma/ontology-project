# Caso 3 · Contribución en Buen Fin México (`2025` vs. `2026`)

**Ámbito:** Caso de control 3 (`buen_fin_mx_comparable_cohorts` y `buen_fin_2026_mx_topline`) · Preguntas 2, 3, 5 y 6 de [preguntas.md](../../demo/preguntas.md).  
**Objetivo:** Reconstruir de forma comparable la rentabilidad de Buen Fin en México (`13–17 nov` de `2025` y `2026`, madurando devoluciones hasta el `23 nov 18:30 UTC` de cada año), desglosando `SHOP-MX` y `AMZ-MX-REMOTE` antes de costos agregados y separando pauta diaria, cargos de importación del comprador y el recargo logístico de `USD 1,824.00`.

> **Dependencias compartidas (reutilizadas):**
> - Catálogo y rutas de [Caso 1](./caso-01-v001-compras.md) (`V-*`, `SHOP-MX`, `AMZ-MX-REMOTE`, `3PL-US`, `FBA-US`).
> - Pipeline de pedidos/reembolsos Shopify y reglas bitemporales de [Caso 2](./caso-02-reembolso-tardio.md).
> - Arquitectura del agente en [harness.md](../harness.md).

---

### Cifras y evidencia de control
- **Topline 2026 antes de devoluciones (`13–17 nov`):** `SHOP-MX` = `303` pedidos pagados (`555,337.26 MXN` en centavos `55,533,726`); `AMZ-MX-REMOTE` = `173` pedidos pagados (`280,966.20 MXN` en centavos `28,096,620`).
- **Cohorte comparable `2025` (madurez al `2025-11-23T18:30:00Z`):**
  - `AMZ-MX-REMOTE`: `147` pedidos · mercancía tras reembolsos `USD 12,946.54` · contribución ruta `USD 4,911.31`
  - `SHOP-MX`: `323` pedidos · mercancía tras reembolsos `USD 30,492.10` · contribución ruta `USD 19,186.45`
  - Publicidad MX: `-USD 1,126.42` · recargo agregado: `USD 0.00` → **Contribución neta `2025`: `USD 22,971.34`**
- **Cohorte comparable `2026` (madurez al `2026-11-23T18:30:00Z`):**
  - `AMZ-MX-REMOTE`: `173` pedidos · mercancía tras reembolsos `USD 15,395.63` · contribución ruta `USD 6,211.66`
  - `SHOP-MX`: `303` pedidos · mercancía tras reembolsos `USD 30,432.99` · contribución ruta `USD 16,269.96`
  - Publicidad MX: `-USD 1,443.08` · recargo agregado `CARRIER-PEAK-DEMO`: `-USD 1,824.00` → **Contribución neta `2026`: `USD 19,214.54`**
- **Error que detecta:** Prorratear el recargo agregado de `USD 1,824.00` entre líneas de pedido, descontar dos veces comisiones de pasarela/Amazon, incluir `import_charges` como ingreso del vendedor, o no reconstruir 2025 con la misma ventana de madurez (`23 nov 18:30 UTC`).

---

## Pasos de implementación

1. **Bronze (tu código Python)**
   - **Qué haces:** Además de los archivos de Shopify del Caso 2, seleccionas desde `manifest.json` los lotes históricos desde `2025-11` hasta `delta-2026-11-23T183000Z` de:
     - `amazon/search_orders/amazon-mx/.../page-*.json` y `amazon/financial_transactions/amazon-mx/.../page-*.json`
     - `amazon/fba_returns/amazon-mx/.../data.tsv`
     - `fulfillment/shipments/global/.../data.csv`
     - `fulfillment/shipping_invoices/3pl-us/.../data.csv`
     - `fulfillment/carrier_surcharges/3pl-us/delta-2026-11-23T183000Z/data.csv`
     - `fulfillment/import_charges/crossborder/.../data.csv`
     - `meta_ads/campaign_insights/meta-mx/.../page-*.json` y `google_ads/campaign_metrics/google-mx/.../page-*.json`
     - `operations/campaign_product_mapping/global/snapshot-2026-11-23T140000Z/data.csv`
     - `operations/fx/global/snapshot-2026-11-23T140000Z/data.csv`
     - `operations/promotions/global/.../data.csv`
     - `operations/documents/global/snapshot-2026-11-23T140000Z/promotion_policy.md`
     - `operations/documents/global/snapshot-2026-11-23T140000Z/shipping_sla_policy.md`
     - `operations/documents/global/delta-2026-11-23T183000Z/carrier_invoice.pdf`
     - `operations/documents/global/delta-2026-11-23T183000Z/email_3pl_peak_surcharge_sla.md` *(correo operativo del 3PL explicando el recargo pico `USD 1,824` y el techo temporal de `10` días en `SHOP-MX`, compartido también con Soporte)*
   - **Repos que entran:** Ninguno.

2. **Silver (tu SQL/Python + *Semantica* opcional)**
   - **Qué haces:**
     - Normalizas pedidos Amazon (`orderId`, `orderItemId`, `marketplaceId = A1AM78C64UM0Y8` → `AMZ-MX-REMOTE`) y eventos financieros (`transactionId`, `net_minor`, `fx_mxn_per_usd`), evitando duplicar por paginación.
     - Unificas publicidad diaria: Meta (`spend` en moneda de cuenta `MXN`) y Google (`CAST(metrics.costMicros AS DECIMAL) / 1000000` en `MXN`).
     - Conviertes montos de `MXN` a centavos de `USD` por evento usando `fx_mxn_per_usd` en transacciones y `operations/fx` por fecha en gasto diario de medios (`ROUND_HALF_UP` al centavo).
     - Separas explícitamente `import_charges` (`charged_to = "buyer"`) y mantienes `carrier_surcharges` (`CARRIER-PEAK-DEMO`, periodo `2026-11-13` a `2026-11-17`, `scope = SHOP-MX`, `known_at = 2026-11-23T16:30:00Z`) en su grano original de **ruta y periodo**.
     - Conservas el vínculo opcional de `customerJourneySummary.lastVisit.utmParameters` en Shopify sin exigir atribución al 100 % de los pedidos.
   - **Qué aplicas de *Semantica*:** Solo útil si en clientes reales los nombres de campañas o `utm_campaign` no traen `campaign_id`; en Brumaveta cruzas por clave exacta (`campaign_id` y `campaign_product_mapping`).

3. **Gold (tus modelos `dbt-duckdb` y vistas SQL en DuckDB)**
   - **Qué haces:** Construyes las vistas versionadas de contribución reproducible (`gold_contribucion_ruta_cohorte` y `gold_puente_buen_fin_mx`) aplicando exactamente la regla de negocio:
     - **Cohorte:** pedidos pagados (`status = 'paid'`) en mercado `MX` con fecha de compra `YYYY-11-13` a `YYYY-11-17` y eventos con `known_at <= YYYY-11-23T18:30:00Z`.
     - **Por ruta (`SHOP-MX` y `AMZ-MX-REMOTE`):** `SUM(net_minor_usd_cents)` *(ya neta de comisiones y reembolsos)* `− SUM(cogs_despachado_usd_cents)` `+ SUM(cogs_restock_usd_cents)` `− SUM(flete_shipping_invoices_usd_cents)`.
     - **Consolidado México:** `SUM(contribucion_rutas) − SUM(medios_mx_usd_cents) − recargo_agregado_usd_cents` (sumado **una sola vez** al consolidado cuando `known_at <= T`).
     - Expones también el desglose por variante/canal para las preguntas 3 y 5 (producto estrella y comparación de rutas hacia México).
   - **Repos que entran:** Ninguno; toda la aritmética financiera y cambiaria vive en SQL.

4. **Ontología y evidencia (`RDFLib` + `pySHACL` + *OntoBricks* y *TrustGraph*)**
   - **Qué reutiliza de Casos 1 y 2:** `of:Variante`, `of:Promocion` (`BF-MX-2025-*`, `BF-MX-2026-*`), `of:Ruta` (`SHOP-MX`, `AMZ-MX-REMOTE`), `of:Pedido`, `of:LineaPedido`, `of:TransaccionPago` y `of:Reembolso`.
   - **Qué nodos y relaciones agrega (conexión Ventas ↔ Marketing ↔ Costos agregados):**
     - **Nuevos nodos:** `of:Campaña`, `of:ObservacionGasto`, `of:RecargoRuta`, `of:FacturaFlete`, `of:CargoImportacion`, `of:PoliticaComercial`.
     - **Relaciones:**
       - `of:Campaña → of:tieneGastoDiario → of:ObservacionGasto` (con moneda de origen y tasa FX aplicada).
       - `of:Campaña → of:impulsaPromocion → of:Promocion` y `of:Campaña → of:apuntaAVariante → of:Variante` (desde `campaign_product_mapping`, manteniendo la granularidad muchos-a-muchos sin repartir gasto por SKU en el grafo base).
       - `of:RecargoRuta → of:aplicaARuta → of:Ruta` (`SHOP-MX`, periodo `13–17 nov`, **sin** enlace directo a `Pedido`).
       - `of:Pedido → of:tieneCargoImportacion → of:CargoImportacion` (`pagadoPor = "buyer"`).
     - **Validación SHACL:** Prohíbe que `of:RecargoRuta` se vincule a pedidos individuales y exige `of:monedaOrigen` y `prov:wasDerivedFrom` en `ObservacionGasto` y `RecargoRuta`.
   - **Evidencia `PROV-O`:** Enlaza `bv:surcharge-CARRIER-PEAK-DEMO` a la fila 2 de `raw/fulfillment/carrier_surcharges/3pl-us/delta-2026-11-23T183000Z/data.csv` y a la página 1 de [carrier_invoice.pdf](../../demo/documentos/carrier_invoice.pdf), y vincula `promotion_policy.md` por líneas/sección.

5. **Capa semántica y harness (referencia a [harness.md](../harness.md))**
   - Reutiliza [harness.md](../harness.md) y registra:
     - **Glosario (*EvoOntology*):** `cohorte_buen_fin`, `contribucion_ruta_usd`, `recargo_agregado`, `gasto_medios_mx`, `cobertura_utm` y `cargo_importacion_comprador`.
     - **Herramientas tipadas:** consulta SQL parametrizada de puente de contribución por año/ruta/corte y consulta SPARQL para recorrer qué campañas, promociones y costos de ruta afectaron el periodo.
     - **Permiso por rol:** si el actor es **Marketing**, puede consultar gasto, clicks, conversiones reportadas y cobertura UTM, pero la compuerta del harness bloquea costos unitarios (`COGS`), margen y facturas de proveedor.
     - **`EvaluationGate`:** compara 2025 vs. 2026 al centavo contra `expected.json -> cases.buen_fin_2026_mx_topline` y `cases.buen_fin_mx_comparable_cohorts`.
