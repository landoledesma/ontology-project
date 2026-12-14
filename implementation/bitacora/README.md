# Bitácora Histórica de Construcción por Bloques (`bloque-00` → `bloque-06-v3`)

> **Aviso importante antes de leer esta carpeta:**
> Esta carpeta es un **registro histórico y técnico de cómo se construyó el proyecto paso a paso** (el razonamiento del equipo y de los agentes, las decisiones de implementación y la evidencia de pruebas bloque por bloque).
>
> - **Si solo quieres correr el PoC, ejecutar el experimento con otro modelo/proveedor o hacerle preguntas a la ontología:** **NO necesitas leer estas bitácoras.** Ve directamente a la [guía de arranque y ejecución (`app/README.md`)](../../app/README.md).
> - **Si quieres ver los experimentos justos v2 ya ejecutados** (PostgreSQL + Apache AGE + 6 primitivas genéricas vs. `text_to_sql_gold` / `text_to_sql_silver`): revisa [ejemplos-experimentos/](../ejemplos-experimentos/README.md).
> - **Si quieres entrar a las entrañas del proyecto** para entender cómo se diseñó, validó y replicó la ontología desde cero (por si luego quieres replicar la metodología en otro negocio), aquí está el rastro auditable completo.

---

## Índice de construcción completada

| Archivo | Qué construyó y validó |
| :--- | :--- |
| [bloque-00-completado.md](./bloque-00-completado.md) | Prerrequisitos locales (Python, `uv`, dataset `brumaveta-raw.zip`, Podman + Compose). |
| [bloque-01-completado.md](./bloque-01-completado.md) | Infra Podman (`Azurite` + `PostgreSQL`) + Pipeline Bronze/Silver/Gold + Ontología v1 inicial (Caso 1 `V-001`). |
| [bloque-02-completado.md](./bloque-02-completado.md) | Harness `Pydantic AI`, `ModelFactory` multiproveedor, `EvaluationGate` A/B y REPL. |
| [bloque-03a-completado.md](./bloque-03a-completado.md) | Ampliación Casos 2–5 (reembolsos bitemporales, Buen Fin MX, caja vs. vencimientos, conciliación `PO-00663`). |
| [bloque-03b-completado.md](./bloque-03b-completado.md) | Ampliación Casos 6–9 (Meta/fletes/RBAC Soporte, stock envejecido `V-076`, auditoría 3PL-US, CRO móvil). |
| [bloque-04-completado.md](./bloque-04-completado.md) | API `FastAPI`, worker en cola PostgreSQL, contenedores Podman y Demo Web + SSE. |
| [bloque-05-v2-age-primitivas-completado.md](./bloque-05-v2-age-primitivas-completado.md) | **Evolución v2:** Migración a **PostgreSQL 16 + Apache AGE 1.5.0 (openCypher)** como motor de grafo/búsqueda, validación bloqueante transaccional (cero `rdflib`/`pyshacl` en runtime), **6 primitivas semánticas genéricas**, baseline justo con capa Gold (`text_to_sql_gold`) y batería **Holdout**. |
| [bloque-06-v3-single-graph-scd2-completado.md](./bloque-06-v3-single-graph-scd2-completado.md) | **Arquitectura Empresarial v3:** Evolución de 2 grafos por corte a **1 único grafo Apache AGE por tenant (`tenant_taller_brumaveta`) con SCD Tipo 2**, `ontology.evidence_index` deduplicado, modo operativo «Vigente (hoy)» por defecto + auditoría `as_of`, `observed_unit_price_usd_cents` en Gold, suite de escala (`44/44`) y benchmark justo `15/16` (93.8%) con `claude-haiku-5-5`. |

---

## Plantilla de referencia (solo si amplías el proyecto con nuevos bloques)

Si en el futuro decides extender la ontología con nuevos bloques de [SPEC.md](../SPEC.md), usa esta estructura para documentar el cierre:

```markdown
# Cierre del Bloque XX · <Nombre del bloque>

- **Fecha:** YYYY-MM-DD
- **Responsable / Agente:** <nombre o sesión>
- **Estado:** COMPLETADO (o PARCIAL / BLOQUEADO)
- **Validación del bloque anterior:** <comando ejecutado y resultado>

## 1. Resumen de lo implementado
- Lista breve de componentes, modelos, herramientas o servicios construidos.

## 2. Archivos creados o modificados
- `app/...` — descripción breve

## 3. Evidencia de pruebas y compuerta de aceptación (Gate XX)
Pegar los comandos exactos ejecutados y su salida verificada.

## 4. Checklist de criterios de aceptación de SPEC.md
- [x] Criterio 1 — verificado con ...

## 5. Desviaciones, notas técnicas o pendientes
- Limitaciones conocidas o variables requeridas en `.env`.
```
