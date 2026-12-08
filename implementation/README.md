# Implementación del PoC · Ecommerce Ontology (Taller Brumaveta)

Esta carpeta coordina la construcción paso a paso del PoC de **Company Brain** en local (con **Podman**, **Azurite**, **PostgreSQL**, **DuckDB + dbt-duckdb**, **RDFLib/pySHACL**, **Pydantic AI** y **FastAPI**) manteniendo cada componente desacoplado para migrar 1:1 a **Azure** cuando se habiliten los recursos en la nube.

## Mapa de documentos

- [**app/README.md**](../app/README.md) — Guía de arranque y verificación desde cero para desarrolladores y agentes de IA (prerrequisitos, instalación, contenedores, pipeline `run-all`, `pytest` y Langfuse).
- [**SPEC.md**](./SPEC.md) — Especificación técnica canónica: decisiones cerradas, arquitectura desacoplada Local ↔ Azure, estructura del código, reglas no negociables y definición detallada de cada bloque con sus compuertas de validación.
- [**ESTADO.md**](./ESTADO.md) — Tablero vivo de avance por bloque (`PENDIENTE`, `EN PROGRESO`, `COMPLETADO`) y registro de prerrequisitos del entorno.
- [**PROMPTS.md**](./PROMPTS.md) — Prompts listos para copiar y pegar para arrancar el Bloque 1, continuar automáticamente al siguiente bloque validando el anterior o paralelizar el Bloque 3 con `/swarm`.
- [**bitacora/**](./bitacora/README.md) — Carpeta donde cada agente o desarrollador deja el reporte auditable de cierre al completar un bloque (`bloque-01-completado.md`, `bloque-02-completado.md`, etc.).

## Flujo de trabajo obligatorio entre bloques

1. **Leer** [SPEC.md](./SPEC.md) y [ESTADO.md](./ESTADO.md).
2. **Verificar el bloque anterior:** comprobar que existe `bitacora/bloque-0(N-1)-completado.md` y re-ejecutar sus comandos de validación antes de escribir código del bloque `N`.
3. **Construir únicamente el alcance del bloque `N`** dentro de `app/`.
4. **Validar con pruebas reales** (no dar por terminado un bloque sin ejecutar sus criterios de aceptación).
5. **Documentar el cierre:** crear `bitacora/bloque-0N-completado.md` siguiendo la [plantilla de bitácora](./bitacora/README.md) y actualizar [ESTADO.md](./ESTADO.md).

## Referencias funcionales del PoC

- [Arquitectura candidata en Azure](../arquitectura-azure/README.md) · [Pipeline SVG](../arquitectura-azure/arquitectura-pipeline-datos-azure.svg) · [Harness SVG](../arquitectura-azure/arquitectura-harness-azure.svg)
- [Plan 1 · Pipeline y ontología (steps.md)](../docs/steps.md)
- [Plan 2 · Harness del agente (harness.md)](../docs/harness.md)
- [Mapa de los 9 casos de implementación](../docs/casos/README.md)
- [Dataset sintético y guía de carga](../demo/README.md) · [Preguntas y casos de control](../demo/preguntas.md)
