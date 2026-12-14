# Implementación y Evidencia · PoC Ecommerce Ontology (Taller Brumaveta)

> **¿Solo quieres correr el proyecto o evaluar un modelo?**
> No necesitas leer esta carpeta para arrancar. Ve directo a [**`app/README.md`**](../app/README.md) (arranque con `scripts/bootstrap.ps1` y ejecución con `cli run-experiment`).

Esta carpeta conserva la **memoria técnica de cómo se construyó el PoC** (arquitectura, especificación, bitácoras de construcción paso a paso y ejemplos de experimentos ya ejecutados) para que cualquiera pueda auditar el diseño o replicar la metodología en otro negocio.

## Mapa de documentos

- [**app/README.md**](../app/README.md) — **Punto de entrada operativo:** guía de arranque, `scripts/bootstrap.ps1`, `cli doctor`, comando unificado `cli run-experiment` (3 vías + Holdout) y preguntas personalizadas.
- [**ejemplos-experimentos/**](./ejemplos-experimentos/README.md) — **Experimentos justos v2 ejecutados:** resultados limpios sobre PostgreSQL + Apache AGE + 6 primitivas genéricas vs. baseline justo con acceso a capa Gold (`text_to_sql_gold`) y `text_to_sql_silver` en **Langfuse v4**.
- [**ESTADO.md**](./ESTADO.md) — Tablero vivo con el estado actual de bloques (`0`–`5 v2`), tests verificados (`39/39`) y resultados vigentes.
- [**bitacora/**](./bitacora/README.md) — **Registro histórico de construcción (`bloque-00` → `bloque-05-v2`):** evidencia de cómo el equipo y los agentes construyeron y evolucionaron el proyecto paso a paso *(referencia técnica, no requerida para correr el experimento)*.
- [**SPEC.md**](./SPEC.md) — Especificación técnica canónica: decisiones de diseño, arquitectura Local ↔ Azure y reglas no negociables.
- [**PROMPTS.md**](./PROMPTS.md) — Prompts históricos utilizados durante la construcción inicial por bloques.

## Referencias funcionales del PoC

- [Arquitectura candidata en Azure](../arquitectura-azure/README.md) · [Pipeline SVG](../arquitectura-azure/arquitectura-pipeline-datos-azure.svg) · [Harness SVG](../arquitectura-azure/arquitectura-harness-azure.svg)
- [Plan 1 · Pipeline y ontología (steps.md)](../docs/steps.md)
- [Plan 2 · Harness del agente (harness.md)](../docs/harness.md)
- [Mapa de los 9 casos de implementación](../docs/casos/README.md)
- [Dataset sintético y guía de carga](../demo/README.md) · [Preguntas y casos de control](../demo/preguntas.md)
