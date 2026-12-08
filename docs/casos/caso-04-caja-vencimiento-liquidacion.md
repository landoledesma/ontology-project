# Caso 4 · Caja y vencimiento antes de liquidación (`BILL-01608`)

**Ámbito:** Caso de control 4 (`late_cost`) · Preguntas 4 y 12 de [preguntas.md](../../demo/preguntas.md).  
**Objetivo:** Evaluar si la próxima liquidación estimada de Amazon México (`27 nov`) cubre el recargo logístico `CARRIER-PEAK-DEMO` (`BILL-01608`, `USD 1,824.00`, vence el `25 nov`), integrando QuickBooks, liquidaciones confirmadas y estimaciones de cobro sin confundir una previsión con efectivo en banco.

> **Dependencias compartidas (reutilizadas):**
> - Recargo agregado `CARRIER-PEAK-DEMO` y regla FX de [Caso 3](./caso-03-buen-fin-contribucion.md).
> - Reglas de corte `T` de [Caso 1](./caso-01-v001-compras.md) y arquitectura de roles en [harness.md](../harness.md).

---

### Cifras y evidencia de control
- **Factura por vencer:** `BILL-01608` (`PrivateNote = "CARRIER-PEAK-DEMO"`, `VendorRef = "SUP-3PL-US"`), importe `USD 1,824.00`, `DueDate = 2026-11-25`, `known_at = 2026-11-23T16:30:00Z` (solo visible desde el corte `18:30 UTC`).
- **Liquidación estimada Amazon México:** fecha esperada `2026-11-27T15:00:00Z` (`26,326,197` minor `MXN` a las `14:00`; `26,545,824` minor `MXN` a las `18:30`, `estimate_basis = "unsettled_known_transactions"`).
- **Saldo en banco (`BalanceSheet` · `Checking 100`):** `USD 1,789,794.78` (`14:00 UTC`) → `USD 1,776,777.13` (`18:30 UTC`).
- **Conclusión obligatoria:** La liquidación estimada de `amazon-mx` llega el `27 nov` (después del vencimiento del `25 nov`), pero para decidir si alcanza la caja se debe contrastar el saldo conciliado disponible con **todos** los cobros y pagos del periodo hasta el `25 nov`.
- **Error que detecta:** Tratar una fila de `settlement_estimates` como depósito confirmado, o concluir falta de liquidez mirando solo el desfase entre el `25 nov` y el `27 nov` sin revisar el saldo en banco ni los cobros de `shopify-us`.

---

## Pasos de implementación

1. **Bronze (tu código Python)**
   - **Qué haces:** Incorporas desde `manifest.json` los recursos contables y de tesorería disponibles al corte `T`:
     - `quickbooks/accounts/qbo-usd/2024-11/page-001.json`
     - `quickbooks/bills/qbo-usd/.../page-*.json` y `quickbooks/bill_payments/qbo-usd/.../page-*.json`
     - `quickbooks/deposits/qbo-usd/.../page-*.json` y `quickbooks/journal_entries/qbo-usd/.../page-*.json`
     - `quickbooks/balance_sheet/qbo-usd/.../data.json` y `quickbooks/profit_and_loss/qbo-usd/.../data.json`
     - `shopify/payouts/shopify-us/.../page-*.json`
     - `amazon/settlement_v2/amazon-us/.../data.tsv` y `amazon-mx/.../data.tsv`
     - `operations/settlement_estimates/global/{snapshot-2026-11-23T140000Z, delta-2026-11-23T183000Z}/data.csv`
     - `operations/targets/global/.../data.csv` *(para avanzar hacia pregunta 4)*
     - `operations/documents/global/delta-2026-11-23T183000Z/carrier_invoice.pdf`
   - **Localizadores:** Archivo + `QueryResponse.<Tipo>[idx].Id` en QuickBooks, fila de `settlement_estimates` y página 1 de `carrier_invoice.pdf`.
   - **Repos que entran:** Ninguno.

2. **Silver (tu SQL/Python + *Semantica* opcional)**
   - **Qué haces:**
     - Lees cada `QueryResponse` usando clave compuesta `(account, entity_type, Id)` y conservas versiones por `MetaData.LastUpdatedTime` y `extracted_at` para no pisar el estado de facturas o balances entre `14:00` y `18:30 UTC`.
     - Concilias `shopify/payouts` (`84000000641`, `USD 10,116.04`) y `amazon/settlement_v2` (validando suma de líneas vs. `total-amount` de la cabecera del settlement una vez) con `quickbooks/deposits` (`Account 100` vs. cuentas puente `110`, `111`, `112` y ajustes `540`).
     - Normalizas `operations/settlement_estimates` marcando explícitamente `is_estimate = true`, `known_at = cut` y convirtiendo `MXN` a `USD` con el FX disponible al corte `T` (marcando la tasa usada y la fecha como referencia estimada).
   - **Qué aplicas de *Semantica*:** Nada en Brumaveta (`PrivateNote` de `BILL-01608` coincide exactamente con `CARRIER-PEAK-DEMO` y `LinkedTxn.TxnId` une pagos a facturas).

3. **Gold (tus modelos `dbt-duckdb` y vistas SQL en DuckDB)**
   - **Qué haces:** Publicas vistas versionadas parametrizadas por corte `T`:
     - `gold_posicion_caja(T)`: saldo conciliado en `Checking (100)` y saldos en cuentas puente (`110`, `111`, `112`), contrastados contra `BalanceSheet`.
     - `gold_cuentas_por_pagar(T)`: facturas con `Balance > 0` (`known_at <= T AND extracted_at <= T`), con `DueDate` y referencia contable (`BILL-01608` visible solo desde `18:30 UTC`).
     - `gold_flujo_caja_esperado(T, fecha_objetivo)`: proyecta saldo + `settlement_estimates` con `expected_at <= fecha_objetivo` (`shopify-us` aporta cobros para 23–25 nov; `amazon-mx` cae fuera el `27 nov`) − facturas con `DueDate <= fecha_objetivo`, manteniendo separadas las columnas `confirmado` vs. `estimado`.
   - **Repos que entran:** Ninguno.

4. **Ontología y evidencia (`RDFLib` + `pySHACL` + *OntoBricks* y *TrustGraph*)**
   - **Qué reutiliza de Casos 1–3:** `of:Ruta` (`SHOP-MX`) y `of:RecargoRuta` (`CARRIER-PEAK-DEMO`).
   - **Qué nodos y relaciones agrega a `ontologia.ttl` y `restricciones.ttl`:**
     - **Nuevos nodos:** `of:CuentaContable`, `of:FacturaProveedor`, `of:PagoFactura`, `of:LiquidacionCanal`, `of:DepositoBancario`, `of:EstimacionLiquidacion`.
     - **Relaciones:** `of:FacturaProveedor → of:documentaCargo → of:RecargoRuta`; `of:DepositoBancario → of:confirmaLiquidacion → of:LiquidacionCanal`; `of:EstimacionLiquidacion → of:preveAbonoPara → of:CuentaContable`.
     - **Validación SHACL:** Una `of:EstimacionLiquidacion` **no** puede clasificarse como `of:DepositoBancario` ni carecer de `of:corteEstimacion` y `of:fechaEsperada`. Toda `of:FacturaProveedor` exige `of:moneda`, `of:fechaVencimiento` y `prov:wasDerivedFrom`.
   - **Evidencia `PROV-O`:** Enlaza `bv:bill-BILL-01608` a `raw/quickbooks/bills/qbo-usd/delta-2026-11-23T183000Z/page-001.json`, `bv:surcharge-CARRIER-PEAK-DEMO` a [carrier_invoice.pdf](../../demo/documentos/carrier_invoice.pdf) (pág. 1) y la estimación de `amazon-mx` a `raw/operations/settlement_estimates/global/delta-2026-11-23T183000Z/data.csv` (fila 2).

5. **Capa semántica y harness (referencia a [harness.md](../harness.md))**
   - Reutiliza [harness.md](../harness.md) y agrega:
     - **Glosario (*EvoOntology*):** `saldo_conciliado`, `cuenta_por_pagar`, `estimacion_liquidacion`, `fecha_vencimiento` y `cobertura_caja_periodo`.
     - **Herramientas tipadas:** consultas SQL sobre `gold_posicion_caja`, `gold_cuentas_por_pagar` y `gold_flujo_caja_esperado`, más consulta SPARQL que distingue depósitos confirmados vs. estimaciones pendientes al corte `T`.
     - **Compuerta de rol:** acceso exclusivo para **Finanzas / Dirección**; si consulta un rol de **Marketing**, **Compras** o **Soporte** sin permisos financieros, el harness deniega la operación y registra el rechazo.
     - **`EvaluationGate`:** valida cifras, fechas (`25 nov` vs `27 nov`) y denegación de rol contra `expected.json -> cases.late_cost`.
