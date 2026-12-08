# Prompts de Ejecución por Bloques · PoC Ecommerce Ontology

Estos prompts están diseñados para pegarse directamente en una conversación nueva (o con `/goal` si quieres máxima autonomía) y mantener la disciplina de validación y bitácora definida en [SPEC.md](./SPEC.md).

---

## 1. Prompt para arrancar el Bloque 1 (Infraestructura Podman + Pipeline y Ontología Caso 1)

Úsalo en cuanto completes los 2 pasos pendientes del Bloque 0 (`podman machine` encendida + `podman-compose` / Compose instalado):

```text
Vamos a iniciar la implementación del PoC de Ecommerce Ontology (Taller Brumaveta) siguiendo estrictamente la especificación en `implementation/SPEC.md` y el estado actual en `implementation/ESTADO.md`.

Instrucciones:
1. Primero valida el Bloque 0: comprueba que `podman ps`, `podman compose version` (o `podman-compose --version`), `uv --version` y `verify_dataset.py` funcionan correctamente. Si todo pasa, marca Bloque 0 como COMPLETADO en `implementation/ESTADO.md`.
2. Ejecuta únicamente el **Bloque 1** dentro de `app/`:
   - Configura `pyproject.toml` con `uv`, `.env.example` y `compose.yaml` (Azurite + PostgreSQL 16 usando volúmenes nombrados, sin bind mounts de Windows para Postgres).
   - Levanta Azurite y PostgreSQL con Podman y crea los contenedores Blob `bronze`, `silver`, `gold` y `evidencia` (sin subir `expected.json`).
   - Implementa `packages/core` (`Settings`, contratos Pydantic, `StoragePort` con adaptadores Azurite y carpeta local, migraciones PostgreSQL).
   - Implementa `services/pipeline` (Bronze verificado por SHA-256, Silver/Gold con DuckDB + `dbt-duckdb` en Parquet para el Caso 1 `V-001` en ambos cortes `14:00` y `18:30 UTC`, Ontología v1 `ontologia.ttl` + `restricciones.ttl` + `TriG` + `PROV-O` validados con `RDFLib` y `pySHACL`, y `Dockerfile`).
3. Ejecuta las pruebas reales del Gate 1 (`pytest tests/test_bloque_01_pipeline.py`) y verifica que se cumplen todos los criterios de aceptación de `SPEC.md` (139/20.70 a las 14:00 UTC, 137/20.40 a las 18:30 UTC, fallo de `pySHACL` sin evidencia, inmutabilidad entre cortes y cero filtración del aviso de las 16:00 a las 14:00).
4. Al terminar y con todas las pruebas en verde, crea `implementation/bitacora/bloque-01-completado.md` siguiendo `implementation/bitacora/README.md` y actualiza `implementation/ESTADO.md` marcando el Bloque 1 como COMPLETADO y el Bloque 2 como LISTO PARA INICIAR. No empieces el Bloque 2 todavía.
```

---

## 2. Prompt universal de continuación (Bloque 2, Bloque 3A, Bloque 3B o Bloque 4)

Úsalo cada vez que quieras avanzar al siguiente bloque sin tener que re-explicar el proyecto:

```text
Continúa la implementación del PoC de Ecommerce Ontology siguiendo `implementation/SPEC.md` y `implementation/ESTADO.md`.

Protocolo obligatorio:
1. Lee `implementation/ESTADO.md` y la última bitácora en `implementation/bitacora/` para identificar qué bloque está completado y cuál sigue.
2. Antes de escribir código nuevo, valida el bloque anterior re-ejecutando sus tests de gate. Si falla algo, corrígelo primero y no avances hasta que esté en verde.
3. Implementa únicamente el **siguiente bloque pendiente** según `implementation/SPEC.md`, respetando todas las reglas de arquitectura (100% Python, Pydantic AI con proveedor configurable Azure AI Foundry / Vertex AI / Vercel AI Gateway, FastAPI sin Spring Boot, Podman con volúmenes nombrados, aislamiento de `expected.json` y bitemporalidad estricta).
4. Ejecuta todos los tests y comandos del gate correspondiente hasta que pasen al 100%.
5. Genera el reporte de cierre `implementation/bitacora/bloque-XX-completado.md` siguiendo `implementation/bitacora/README.md` (incluyendo salidas reales de los comandos) y actualiza `implementation/ESTADO.md`. Detente al cerrar este bloque para revisión.
```

---

## 3. Prompt específico para el Bloque 2 (cuando tengas lista tu API Key de Foundry / Vertex / Vercel)

Si quieres arrancar el Bloque 2 indicando explícitamente el proveedor LLM en `.env`:

```text
Revisa `implementation/ESTADO.md` y valida que el Bloque 1 sigue pasando (`pytest tests/test_bloque_01_pipeline.py`).

Luego ejecuta el **Bloque 2** de `implementation/SPEC.md` (Harness en `services/worker` con Pydantic AI + `EvaluationGate` + REPL para el Caso 1):
- Configura `ModelFactory` soportando `azure_foundry` (principal), `vertex`, `vercel` y `mock` mediante `.env`.
- Ya configuré mis credenciales en `app/.env` usando el proveedor: `[azure_foundry | vertex | vercel | mock]`.
- Corre el `EvaluationGate` en modo dual (`text_to_sql` vs. `ontologia`) y todos los tests del Gate 2.
- Deja el reporte de cierre en `implementation/bitacora/bloque-02-completado.md` y actualiza `implementation/ESTADO.md`.
```

---

## 4. Opción con `/swarm` para el Bloque 3 (solo después de cerrar Bloques 1 y 2)

Una vez cerrados los Bloques 1 y 2 (con el núcleo de pipeline, ontología y harness ya estables), puedes acelerar el Bloque 3 usando `/swarm` en Antigravity:

```text
/swarm Vamos a ejecutar el Bloque 3 (3A y 3B) de `implementation/SPEC.md`. Primero valida que los gates de Bloque 1 y Bloque 2 pasan en verde. Divide el trabajo en pistas independientes sin colisión de archivos (por ejemplo: modelos Silver/Gold de casos 2–5, modelos Silver/Gold de casos 6–9, extensión de ontología/glosario/simulador y un verificador que corra `pytest` + `EvaluationGate` contra `expected.json`). Al finalizar y verificar todos los criterios de aceptación, deja `implementation/bitacora/bloque-03a-completado.md`, `bloque-03b-completado.md` y actualiza `implementation/ESTADO.md`.
```
