# Plan 2 · Harness del Data Analyst Agent (`Ecommerce Ontology`)

El agente no es «un LLM suelto mirando archivos»; el **harness** es la capa de código en Python que envuelve al modelo y controla **qué puede ver, qué herramientas puede llamar, con qué glosario interpreta el negocio, qué reglas de corte respeta y cómo se evalúa antes de publicar**.

> **Nota histórica (v1 → v2):** Este documento conserva el diseño conceptual inicial del arnés (v1, con `LangGraph` + `SPARQL`/`TriG` y benchmark de 2 vías). En la implementación vigente **v2 (Bloque 5)**, el arnés corre en **Pydantic AI** con **6 primitivas genéricas componibles** sobre **PostgreSQL + Apache AGE (openCypher)** y un **benchmark justo de 3 vías** (`ontologia` vs. `text_to_sql_gold` con acceso a la capa semántica Gold sin grafos vs. `text_to_sql_silver`) más batería **Holdout**. Consulta [SPEC.md](../implementation/SPEC.md) y [app/README.md](../app/README.md).

> **Componente desacoplado:** Este documento es el **Plan 2**, separado del **Plan 1 (Pipeline de Datos y Ontología en [steps.md](./steps.md))**. El arnés solo consume por interfaces de solo lectura los artefactos que publica el pipeline (DuckDB/Parquet, grafos **PostgreSQL + Apache AGE** y localizadores `PROV-O`), de modo que ambos pueden desarrollarse, versionarse y probarse por separado.

Cada documento en [`casos/`](./casos/README.md) referencia este archivo e indica únicamente qué **términos de glosario**, **consultas SQL/SPARQL**, **reglas de rol** y **pruebas de regresión** agrega al arnés.

---

## Stack de implementación y experimento A/B

- **Agente y orquestación:** **Data Analyst Agent** implementado con **LangGraph** (flujo de nodos con estado controlado) + **Pydantic** (validación estricta de entrada, contratos de herramientas y salida estructurada `RunResult`).
- **Model Routing:** Abstracción única de proveedor (vía **LiteLLM**, **Azure AI Foundry** o **Vercel AI Gateway**) para enviar el mismo estado y las mismas herramientas a distintos modelos (grandes y pequeños) sin cambiar la lógica de LangGraph.
- **Observabilidad y evaluación LLM (roadmap del arnés):** **Langfuse** (mediante *callbacks* nativos de LangGraph o trazas OpenTelemetry) para registrar cada ejecución por nodo, versión de prompt/glosario, parámetros de modelo, llamadas a herramientas, latencia, tokens, costo y *scores* de la comparativa A/B (complementario a Application Insights / Azure Monitor en infraestructura).
- **Modo dual de evaluación (`text_to_sql` vs. `ontologia`):**
  - **`text_to_sql` (baseline sin ontología):** El agente solo recibe el esquema de tablas (Silver/raw) y una herramienta de SQL libre de solo lectura, **sin** glosario *EvoOntology*, **sin** grafo RDF/SPARQL y **sin** citas `PROV-O`. Sirve para medir en qué trampas cae un Text-to-SQL convencional.
  - **`ontologia` (Ecommerce Ontology completo):** El agente opera con glosario versionado, vistas Gold parametrizadas, consultas SPARQL sobre el grafo TriG del corte `T` y lector de evidencia `PROV-O`.

---

## Arquitectura de ejecución por turno

```text
Pregunta + Tienda + Rol + Corte (T) + Modo (text_to_sql | ontologia) + Modelo
  └─► 1. Compuerta de acceso y presupuesto (antes de consultar)
        └─► 2. Model Router (LiteLLM / Foundry / Vercel) + Contexto según Modo
              ├─► Modo text_to_sql: esquema SQL + consulta SQL libre read-only
              └─► Modo ontologia:   skills + glosario EvoOntology + herramientas Pydantic
                    ├─► SQL Gold (métricas con unidad, moneda, grano y frescura)
                    ├─► Grafo RDF / SPARQL (relaciones en el grafo TriG del corte T)
                    ├─► Evidencia PROV-O (fila CSV, línea JSONL, ruta JSON o página PDF)
                    └─► Simulador de escenarios (proyecciones con supuestos explícitos)
                          └─► 3. Grafo LangGraph y validación de salida (Pydantic RunResult)
                                └─► 4. Bitácora + Langfuse + EvaluationGate (comparativa A/B vs expected.json)
```

---

## 1. Compuerta de acceso y presupuesto (antes de consultar)

- **Qué hace:** Exige `tienda`, `rol` y `corte (T)` en cada turno antes de tocar SQL, grafo RDF o documentos. Valida permisos por dominio:
  - **Dirección / Finanzas:** acceso completo de solo lectura a métricas financieras, tesorería, inventario, políticas y evidencia documental.
  - **Compras:** acceso a catálogo, inventario, despachos, órdenes de compra, recepciones y avisos/correos de proveedor (`PO-*`), sin saldos bancarios ni reportes contables globales.
  - **Marketing:** acceso a gasto de medios, campañas, cobertura UTM, ventas agregadas, embudo de tienda (`analytics/store_funnel_daily`), objeciones de tickets/reseñas y afinidad de canasta; **bloqueado** para costos unitarios (`COGS`), facturas por pagar, tarifarios 3PL y acuerdos de Finanzas.
  - **Soporte (consulta en solo lectura):** acceso a estado de pedido/envío/reembolso, motivos y tickets (`support/tickets`), temas de reseñas (`amazon/item_review_topics`), políticas operativas (`return_and_refund_policy.md`, `shipping_sla_policy.md`) y avisos operativos de SLA/devoluciones del 3PL (`email_3pl_peak_surcharge_sla.md`, `email_3pl_return_inspection_delta.md`); **bloqueado** para `COGS`, contribución/margen, QuickBooks, facturas de proveedor y acuerdos de compras/MOQ. *(Un intento denegado se registra en bitácora y no expone datos).*
- **Aislamiento de corte:** Toda consulta filtra estrictamente por `extracted_at <= T` y `known_at <= T` (incluyendo tickets del delta y correos operativos), y el evaluador mantiene `expected.json` fuera del corpus accesible al agente.
- **Presupuesto e idempotencia:** Fija topes de tiempo, pasos de herramientas y tokens/créditos por ejecución, con clave idempotente para no duplicar corridas.
- **PoC local vs. piloto:** En la PoC local basta un filtro de contexto en Python. En piloto corre detrás de **FastAPI + Entra ID** (ver [arquitectura-harness-azure.svg](../../arquitectura-azure/arquitectura-harness-azure.svg)) con aislamiento por tienda en PostgreSQL y Blob.

---

## 2. Perfil del agente, skills y glosario (patrón *EvoOntology*)

- **Qué hace:** Mantiene **un solo especialista en la PoC** (**Data Analyst Agent** / rol de *Business Analyst*), implementado en **LangGraph**, sin inflar el alcance con un agente separado que redacte o envíe respuestas de tickets. Lo que sí habilita el mismo arnés es un **perfil/lente de consulta de solo lectura para Soporte** sobre la misma ontología, políticas y vistas Gold: el analista explica el *«por qué»* detrás de devoluciones y cargos, y Soporte puede verificar estado de pedido, elegibilidad de devolución y SLA con las **mismas reglas y fuentes** (dejando lista la base para un futuro especialista de Ticket Support).
- **Glosario semántico (`término → definición → consulta`):** Mapea términos de negocio (*«stock vendible»*, *«cobertura en días»*, *«contribución Buen Fin»*, *«liquidación estimada»*, *«flete de retorno»*, *«cumplimiento de SLA»*, *«absorción de flete por política»*) a una vista SQL versionada, una consulta SPARQL o una sección normativa exacta.
- **Por qué importa:** Evita que el modelo adivine nombres de tablas, invente fórmulas distintas entre chat y tablero, mezcle conceptos como gasto diario con factura mensual o reembolso con flete de retorno, o aplique criterios contradictorios entre Finanzas y Soporte. *(En el modo `text_to_sql` de control se omite este glosario a propósito para medir su impacto).*

---

## 3. Herramientas con contratos tipados (el músculo determinista)

El modelo nunca lee `raw/` completo ni ejecuta SQL libre sin control en el modo `ontologia`. Solo llama herramientas de solo lectura con entrada y salida tipadas en **Pydantic** (`MetricQuery`, `GraphQuery`, `EvidenceLookup`, `ScenarioInput` y `RunResult`) dentro del grafo de **LangGraph** (en modo `text_to_sql` de control se habilita únicamente una herramienta `SqlReadOnlyQuery` sobre el esquema Silver/raw sin glosario ni grafo):

1. **Métricas SQL (`Gold` en DuckDB sobre Parquet):**
   - Ejecutan vistas parametrizadas por `corte (T)`, `tienda` y filtros de entidad.
   - Devuelven siempre: `valor`, `unidad`, `moneda_origen` / `moneda_reporte`, `grano`, `corte`, `frescura` y referencias a fuentes.
2. **Grafo RDF / SPARQL (`RDFLib` sobre TriG por corte):**
   - Consultan el grafo nombrado del corte `T` (por ejemplo `bv:corte-20261123T1400Z` vs. `bv:corte-20261123T1830Z`) para recorrer relaciones entre entidades sin lógica ad-hoc en el prompt.
3. **Evidencia (`PROV-O` / patrón *TrustGraph*):**
   - Resuelve un identificador de evidencia (`prov:wasDerivedFrom`) y abre **únicamente** la fila CSV, línea JSONL, nodo JSON o página PDF exacta (saneada en piloto), nunca el archivo o carpeta completos.
4. **Simulador de escenarios (`ScenarioSimulator`):**
   - Recalcula métricas derivadas bajo supuestos explícitos del usuario (ej. aumento de ritmo diario por promoción en `V-001` o descuento/subsidio de envío en `V-076`), etiquetando siempre la salida como **proyección** y validando pisos de política comercial (`24 %` en `promotion_policy.md`).

---

## 4. Salida estructurada y control humano

- **Qué hace:** El modelo interpreta los resultados devueltos por las herramientas y redacta una ficha o respuesta estructurada con:
  - **Cifras exactas y unidad/moneda**
  - **Corte (`T`) y frescura de cada fuente**
  - **Supuestos aplicados** (ej. ventana de 7 días para ritmo o FX del día)
  - **Citas verificables** (localizadores `PROV-O`)
  - **Decisión pendiente / límite del dato**
- **Regla anti-alucinación:** Si falta un dato, falta una tasa FX, no hay ritmo observable (`0` despachos) o el rol no tiene permiso, el harness obliga a reportarlo como **pendiente** o **denegado**, nunca a estimarlo a ciegas.
- **Escrituras futuras (fuera de PoC, para piloto):** El harness separa proponer de ejecutar mediante el ciclo: `Propuesta (ActionProposal) → Aprobación humana → Revalidación de permisos y estado vigente → Ejecución`.

---

## 5. Bitácora, *Model Routing*, observabilidad con *Langfuse* y compuerta de evaluación (*EvaluationGate*)

- **Bitácora estructurada por turno:** Registra actor, tienda, rol, pregunta, corte `T`, `modo` (`text_to_sql` vs. `ontologia`), `modelo` asignado por el router, versión de glosario/prompt, herramientas invocadas, citas devueltas, tokens, latencia y costo.
- **Observabilidad y trazabilidad con *Langfuse*:**
  - Captura *traces* y *spans* por cada nodo de **LangGraph** (compuerta, router, llamadas SQL/SPARQL/PROV-O y validación Pydantic) y parámetros de inferencia (temperatura, modelo, proveedor).
  - Permite versionar y comparar prompts/glosarios, vincular *datasets* de prueba desde [preguntas.md](../../demo/preguntas.md) y guardar *scores* automáticos por caso de control (sin exponer PII ni datos crudos de `raw/`).
  - En producción Azure convive con **Application Insights / Azure Monitor** (infraestructura, alertas de disponibilidad y consumo).
- **Compuerta de regresión y comparativa A/B (`EvaluationGate`):** Antes de publicar cualquier cambio en vistas SQL, `ontologia.ttl`, `restricciones.ttl`, glosario, skills, prompts o enrutamiento de modelos, se ejecuta la batería de regresión contra `expected.json` (reservado al evaluador) cruzando `modo × modelo`:
  - **Text-to-SQL vs. Ontología:** mide exactitud al centavo/decimal, fugas de corte (`14:00` vs. `18:30`), errores trampa (duplicación de `FBA-US`, reparto del recargo de `USD 1,824`, deduplicación de `PO-00663`) y citas verificables.
  - **Model Routing:** compara modelos grandes vs. modelos más rápidos o económicos (vía LiteLLM / Azure AI Foundry / Vercel) sobre el mismo grafo LangGraph.

---

## 6. Estrategia de pruebas por fases (Terminal primero, MCP y Chat Web al final)

Para no gastar tiempo en interfaz ni integraciones externas antes de demostrar que la ontología y el arnés superan a `Text-to-SQL`, el arnés se prueba en tres fases progresivas:

### Fase 1 · Qué probamos primero (Terminal y `EvaluationGate`)
1. **Runner CLI de evaluación automática (`EvaluationGate`):**
   - Un comando en terminal (ej. `python -m harness.eval --mode both --models ... --cut 2026-11-23T1400Z`) que corre en lote las 16 preguntas de [preguntas.md](../../demo/preguntas.md) y los 8 casos de control contra `expected.json`.
   - Entrega una tabla comparativa de **`modo` (`text_to_sql` vs. `ontologia`) × `modelo` (vía Model Routing)** midiendo exactitud al centavo/decimal, trampas evitadas, citas `PROV-O`, latencia, tokens y costo.
2. **Terminal interactiva tipo *Claude Code* (REPL/TUI en Python):**
   - Consola local (con `rich` / `prompt_toolkit` o `textual`) para pruebas manuales e iteración rápida: eliges `rol`, `corte`, `modo` y `modelo`, envías preguntas libres y ves en vivo qué nodo de LangGraph corre, qué SQL/SPARQL llamó y la ficha final con citas. **No requiere HTML ni WebSocket.**

### Fase 2 · Fases finales: Servidor MCP (adaptador opcional sobre el arnés)
- **Para qué entra:** Una vez validado el arnés en terminal, puedes envolverlo en un servidor **MCP** para probarlo o consumirlo desde clientes existentes (**Claude Code**, **Claude Desktop**, **Cursor** o **Antigravity**) sin programar un frontend propio, o cuando escales a varios especialistas.
- **Cómo se conecta (regla de arquitectura):** El servidor MCP va **encima** del arnés, nunca **en lugar** del arnés:
  - Opción A (consulta simple): expone una sola herramienta `ask_analyst(question, role, cut, mode)` que delega directo al `Data Analyst Agent` en LangGraph, conservando intactas la compuerta de acceso, el glosario y las citas `PROV-O`.
  - Opción B (herramientas atómicas): expone `query_gold_metric`, `query_rdf_graph`, `lookup_evidence` y `simulate_scenario` (siempre detrás de la compuerta por `rol` y `corte`).
- **Por qué queda para fases finales:** Un cliente MCP sirve para conversar e integrar herramientas, pero **no sustituye** al `EvaluationGate` por CLI para correr la matriz automática A/B entre `text_to_sql`, `ontologia` y múltiples modelos.

### Fase 3 · Fases finales: Chat HTML + WebSocket / SSE (demo visual opcional)
- Si al cerrar el PoC necesitas mostrar una experiencia visual tipo chat en navegador, basta agregar un endpoint ligero en **FastAPI** con **SSE o WebSocket** que haga *streaming* de los eventos de LangGraph hacia una página HTML mínima. Se deja explícitamente al final para no frenar la validación de datos y modelo.

---

## Qué aporta cada caso al harness

| Caso | Skill / Flujo del analista | Términos clave agregados al glosario | Controles que añade a `EvaluationGate` |
|---|---|---|---|
| [Caso 1 · V-001 Compras](./casos/caso-01-v001-compras.md) | Ficha de disponibilidad y riesgo de promoción | `stock_vendible`, `ritmo_7d`, `cobertura_dias`, `revision_eta_vigente` | `139` / `20.70 d` (14:00) vs. `137` / `20.40 d` (18:30); cita PDF y correo MOQ solo a las 18:30 |
| [Caso 2 · Reembolso tardío](./casos/caso-02-reembolso-tardio.md) | Auditoría de corte e inmutabilidad de deltas | `fecha_efectiva`, `fecha_conocimiento`, `reembolso_al_corte` | `81000004668` solo a las 18:30; ficha 14:00 intacta tras recarga |
| [Caso 3 · Buen Fin México](./casos/caso-03-buen-fin-contribucion.md) | Puente de contribución comparable por ruta y año | `cohorte_buen_fin`, `contribucion_ruta_usd`, `recargo_agregado` | `USD 22,971.34` (2025) vs. `USD 19,214.54` (2026); recargo `1,824` sin prorrateo + correo 3PL |
| [Caso 4 · Caja y vencimiento](./casos/caso-04-caja-vencimiento-liquidacion.md) | Evaluación de liquidez a fecha de vencimiento | `saldo_conciliado`, `cuenta_por_pagar`, `estimacion_liquidacion` | `BILL-01608` vence 25 nov vs. estimado `amazon-mx` 27 nov; bloqueo a rol Marketing y Soporte |
| [Caso 5 · Facturas PO-00663](./casos/caso-05-facturas-duplicadas-po00663.md) | Conciliación orden → recepción → factura → pago | `recepcion_parcial`, `saldo_factura_al_corte`, `pago_aplicado` | Dos facturas de `USD 937.20` no deduplicadas; `BILL-00712` pasa de `937.20` a `0` |
| [Caso 6 · Meta, devoluciones y soporte](./casos/caso-06-publicidad-fletes-devolucion.md) | Conciliación de medios, auditoría de devoluciones/política y consulta de Soporte | `gasto_diario_fx`, `flete_retorno`, `reincorporacion_fisica`, `elegibilidad_devolucion`, `cumplimiento_sla_ruta` | `META-2026-11` (`USD 3,371.14`); contraste de política sobre los 2 fletes `USD 7.35`, tickets/reseñas por SKU y bloqueo financiero al rol Soporte |
| [Caso 7 · V-076 envejecido](./casos/caso-07-v076-stock-envejecido.md) | Simulación de liquidación y piso de margen | `stock_envejecido`, `piso_contribucion`, `proyeccion_escenario` | Piso `24 %` en `promotion_policy.md`; salidas marcadas como proyección |
| [Caso 8 · Auditoría sobrecobros 3PL](./casos/caso-08-auditoria-sobrecobros-3pl.md) | Auditoría de facturas 3PL contra tarifario contractual y pesos reales | `tarifario_3pl_vigente`, `peso_real_pedido_g`, `sobrecobro_3pl_disputable`, `expediente_reclamo_3pl` | `58` líneas sobrepeso (`USD 243.60`, peso máx. `167 g <= 300 g`) + `6` cancelados (`USD 15.00`) = `64` líneas / `USD 258.60`; bloqueo a Marketing y Soporte |
| [Caso 9 · Fricción móvil CRO y poscompra](./casos/caso-09-friccion-movil-cro-poscompra.md) | Diagnóstico de embudo por dispositivo + tickets `size_fit` + afinidad poscompra | `tasa_ficha_a_carrito`, `brecha_movil_escritorio`, `afinidad_canasta_cruzada`, `contribucion_por_sesion_elegible` | `P-01` móvil `3.35 %` vs. escritorio `11.00 %` y pares `8.55 %`, `97` devoluciones `size_fit` y par `V-001` → `V-005` (`175` pedidos) |
