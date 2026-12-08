# Bitácora de Cierre por Bloque

Cada vez que se termine un bloque de [SPEC.md](../SPEC.md), se debe crear aquí un archivo llamado:

- `bloque-01-completado.md`
- `bloque-02-completado.md`
- `bloque-03a-completado.md`
- `bloque-03b-completado.md`
- `bloque-04-completado.md`

Ningún bloque posterior puede arrancar sin que exista el archivo de cierre del bloque anterior con evidencia real de pruebas ejecutadas.

---

## Plantilla obligatoria (`bloque-XX-completado.md`)

```markdown
# Cierre del Bloque XX · <Nombre del bloque>

- **Fecha:** YYYY-MM-DD
- **Responsable / Agente:** <nombre o sesión>
- **Estado:** COMPLETADO (o PARCIAL / BLOQUEADO)
- **Validación del bloque anterior:** <comando ejecutado y resultado>

## 1. Resumen de lo implementado
- Lista breve de los componentes, modelos, herramientas o servicios construidos en este bloque.

## 2. Archivos creados o modificados
- `app/...` — descripción breve

## 3. Evidencia de pruebas y compuerta de aceptación (Gate XX)
Pegar los comandos exactos ejecutados y el resumen literal de su salida (tests pasados, cifras verificadas, validación SHACL, métricas del `EvaluationGate`, etc.).

```text
$ <comando>
<salida verificada>
```

## 4. Checklist de criterios de aceptación de SPEC.md
- [x] Criterio 1 — verificado con ...
- [x] Criterio 2 — verificado con ...

## 5. Desviaciones, notas técnicas o pendientes para el siguiente bloque
- Anotar cualquier decisión de detalle, limitación conocida o variable requerida en `.env` para el bloque siguiente.
```
