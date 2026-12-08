# Caso 7 · Oferta para stock envejecido y simulador (`V-076`)

**Ámbito:** Ampliación #5 de [demo/README.md](../../demo/README.md) · Llave `aged_variant` en `expected.json` · Preguntas 10 y 11 de [preguntas.md](../../demo/preguntas.md).  
**Objetivo:** Identificar el inventario de baja rotación de `V-076` (*Aretes Ceniza · Dorado / M*), calcular su economía unitaria actual por ruta y simular escenarios de descuento, bundle o subsidio de envío respetando el piso de contribución unitaria del `24 %` (`promotion_policy.md`) para estimar caja recuperable y fecha de abono.

> **Dependencias compartidas (reutilizadas):**
> - Catálogo, inventario `3PL-US`/`FBA-US` y rutas de [Caso 1](./caso-01-v001-compras.md).
> - Costos de envío/tarifas de [Caso 3](./caso-03-buen-fin-contribucion.md) y calendarios de liquidación de [Caso 4](./caso-04-caja-vencimiento-liquidacion.md).
> - **Simulador de escenarios (`ScenarioSimulator`)** descrito en [harness.md](../harness.md).

---

### Datos de control observados (`V-076`)
- **Identidad (`catalog/variant_mapping`):** `V-076`, `sku = BRV-076`, `title = Aretes Ceniza`, `variant_title = Dorado / M`, `cost_usd_cents = 1883` (`USD 18.83`), precio catálogo `USD 57.00` (`5700` centavos), `amazon_mx_eligible = 1`.
- **Stock al corte (`23 nov 2026`, `14:00` y `18:30 UTC`):**
  - `3PL-US`: `284` disponibles (`0` comprometidas) · valor al costo `USD 5,347.72`.
  - `FBA-US`: `238` disponibles (`0` reservadas) · valor al costo `USD 4,481.54`.
  - **Total parado:** `522` unidades (`USD 9,829.26` en costo de inventario).
- **Rotación observada (`inventory_movements`):** solo `18` movimientos desde el `1 nov 2024` (`6` despachos en `3PL-US` y `2` en `FBA-US`); último despacho registrado el `2026-10-18` (`MV-0129431`). Cobertura al ritmo de `7` días previos = **`«sin ritmo observable»`** (`0` despachos).
- **Regla de política (`promotion_policy.md`):** piso de contribución unitaria del escenario base = **`24 %`**.

---

## Pasos de implementación

1. **Bronze (tu código Python)**
   - **Qué haces:** Reutilizas los archivos ya verificados de catálogo, inventario, despachos, rutas, costos logísticos, promociones y política comercial:
     - `catalog/variant_mapping/global/2024-11/data.csv`
     - `fulfillment/inventory_movements/{3pl-us, fba-us}/.../data.csv`
     - `fulfillment/inventory_snapshots/3pl-us/.../data.csv` y `amazon/fba_inventory_daily/amazon-us/.../data.tsv`
     - `operations/routes/global/2024-11/data.csv`
     - `fulfillment/shipping_invoices/3pl-us/.../data.csv` y `amazon/financial_transactions/.../page-*.json` *(referencia de tarifas/comisiones observadas por ruta)*
     - `operations/settlement_estimates/global/.../data.csv` y `operations/fx/global/.../data.csv`
     - `operations/documents/global/snapshot-2026-11-23T140000Z/promotion_policy.md`
   - **Repos que entran:** Ninguno.

2. **Silver (tu SQL/Python + *Semantica* opcional)**
   - **Qué haces:**
     - Reconstruyes la línea temporal completa de movimientos de `V-076` en `3PL-US` y `FBA-US` para obtener `fecha_ultimo_despacho` (`2026-10-18`) y `dias_sin_movimiento` al corte `T`.
     - Consolidas parámetros unitarios observables por ruta (`SHOP-US`, `SHOP-MX`, `AMZ-US`, `AMZ-MX-REMOTE`): precio efectivo en moneda de ruta, tasa de comisión de pasarela o Amazon (`referral` / `processor`), tarifa FBA o flete promedio `3PL`, `COGS = USD 18.83` y rezago estándar de liquidación por canal (`3–4` días hábiles bancarios en Shopify vs. ciclo catorcenal en Amazon).
   - **Qué aplicas de *Semantica*:** Nada en Brumaveta.

3. **Gold (tus modelos `dbt-duckdb` y vistas SQL en DuckDB)**
   - **Qué haces:**
     - `gold_stock_envejecido(T)`: rankea variantes por `dias_sin_despacho`, `stock_vendible_total` y `valor_inventario_costo_usd` (posiciona `V-076` con `522` uds y `USD 9,829.26` de capital inmovilizado).
     - `gold_economia_unitaria_ruta(variant_id, T)`: entrega precio lista, comisiones estimadas, logística promedio, costo estándar y contribución unitaria base por ruta (en `USD` y `%`), junto con el ritmo `7d` (devuelve `«sin ritmo observable»` para `V-076`).
   - **Repos que entran:** Ninguno; la simulación paramétrica ocurre sobre estas cifras base deterministas.

4. **Ontología y evidencia (`RDFLib` + `pySHACL` + *OntoBricks* y *TrustGraph*)**
   - **Qué reutiliza de Casos 1–4:** Toda la ontología existente (`of:Variante`, `of:GrupoStock`, `of:MovimientoStock`, `of:Ruta`, `of:Promocion`, `of:EstimacionLiquidacion`, `of:PoliticaComercial`).
   - **Qué relaciones agrega a `ontologia.ttl` y `restricciones.ttl`:**
     - Enlaza explícitamente `of:Promocion / of:EscenarioPromocional → of:sujetaAPolitica → of:PoliticaComercial` (`promotion_policy.md`, piso `24 %`).
     - **Validación SHACL:** Toda instancia de política comercial debe declarar `of:pisoContribucionPct` y `prov:wasDerivedFrom`; un escenario que vulnere el piso debe marcarse como `of:bajoPisoPolitica = true` en lugar de presentarse como oferta aprobada.
   - **Evidencia `PROV-O`:** Enlaza los saldos de `V-076` a sus filas de snapshot (`3PL-US` y `FBA-US`), la última salida a `MV-0129431` y el piso del `24 %` a `raw/operations/documents/global/snapshot-2026-11-23T140000Z/promotion_policy.md` (línea 3).

5. **Capa semántica y harness (referencia a [harness.md](../harness.md))**
   - Reutiliza [harness.md](../harness.md) activando el **Simulador de escenarios (`ScenarioSimulator`)**:
     - **Glosario (*EvoOntology*):** `stock_envejecido`, `capital_inmovilizado_costo`, `piso_contribucion_24pct`, `descuento_maximo_permitido`, `volumen_equilibrio` y `proyeccion_escenario`.
     - **Herramientas tipadas:** consultas SQL de `gold_stock_envejecido` y `gold_economia_unitaria_ruta` + llamada a `ScenarioSimulator(variant_id="V-076", route_id, discount_pct, shipping_subsidy, target_units)` que recalcula contribución unitaria, verifica el piso `24 %`, estima efectivo neto y proyecta fecha de abono.
     - **Regla de transparencia del arnés:** El resultado del simulador **siempre** se etiqueta como **proyección sujeta a supuestos** de elasticidad/demanda y recuerda que no existe ritmo reciente en `V-076` (`«sin ritmo observable»`).
     - **`EvaluationGate`:** verifica que `V-076` sea identificada como variante envejecida (`expected.json -> cases.aged_variant`), que los saldos `284` + `238` coincidan al corte y que el simulador respete el piso del `24 %` de `promotion_policy.md`.
