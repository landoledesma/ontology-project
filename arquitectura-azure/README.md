# Arquitectura candidata de Company Brain en Azure

Esta propuesta describe cómo llevar una decisión de negocio a un piloto en Azure con datos reales de una tienda. El primer caso del diagrama es explicar una variación de margen con pedidos, devoluciones, pauta y costos. Los servicios y controles siguientes son candidatos y requieren validación con el cliente.

## Diagramas

- [Pipeline de datos (SVG)](./arquitectura-pipeline-datos-azure.svg)
- [Harness de API, agentes y herramientas (SVG)](./arquitectura-harness-azure.svg)
- [Vista combinada anterior (SVG)](./arquitectura-company-brain-azure.svg)
- [Archivo editable en Excalidraw](./arquitectura-company-brain-azure.excalidraw)

## Punto de partida

El taller de Brumaveta usa el ZIP sintético, Python, **DuckDB + dbt-duckdb** sobre archivos **Parquet** en bucket local (o **Azurite** en Podman/Docker), y **PostgreSQL 16 + Apache AGE 1.5.0 (`openCypher`) + `pg_trgm`** como motor unificado para el grafo ontológico por corte, búsqueda documental (`ontology.evidence_index`), linaje y versiones publicadas. Empieza por Compras y reproduce los dos cortes antes de incorporar Finanzas y Marketing. Para un piloto con datos reales, la selección de fuentes y servicios parte de la decisión acordada con el cliente. [Plan de implementación del taller](../plan-company-brain.html) · [Demo de Brumaveta](../demo/README.md)

## Paso 0 · Acordar el alcance y clasificar los datos

Antes de conectar una cuenta, el dueño del proceso elige una decisión, el indicador que la respalda y quién validará el resultado. Para el caso de margen, Finanzas acuerda moneda, periodo, fuente contable y tolerancia de conciliación. El administrador del cliente autoriza las cuentas, los recursos y los permisos de **solo lectura** necesarios para ese cálculo.

Ingeniería y el responsable de datos registran por fuente los campos autorizados, los identificadores personales (PII), los textos libres y los documentos que pueden contenerlos. Para cada uno acuerdan si se omite, se redacta o requiere custodia restringida, junto con responsable y plazo de conservación. **La primera extracción requiere que el cliente apruebe el inventario, los permisos y el criterio de aceptación del indicador.**

## Del primer lote a la primera consulta

| Paso | Trabajo | Prueba de aceptación |
| --- | --- | --- |
| 1 · Conectores y Bronze | Ejecutar los conectores autorizados (Python + dlt) en un Container Apps Job. Usar identidad administrada para Azure y guardar los secretos OAuth de cada tienda en Key Vault. Guardar los originales por tienda y lote en Blob, con cifrado en reposo y TLS en tránsito. El manifiesto conserva origen, corte, versión de contrato, conteo y SHA-256. | Procesar una extracción incremental paginada. Ante un límite de peticiones, respetar la espera del proveedor. Ante un token vencido, renovarlo o pedir reautorización. Confirmar el cursor en PostgreSQL solo después de guardar el lote completo en Blob. Interrumpir y repetir la carga debe conservar las mismas claves y conteos. |
| 2 · Silver y privacidad | Validar el contrato y aplicar el tratamiento de PII descrito abajo con **DuckDB + dbt-duckdb** en el Container Apps Job antes de publicar Silver como **Parquet** versionado en Blob. Unificar claves, moneda y fechas de evento, conocimiento y extracción, y registrar el linaje del lote en PostgreSQL. | Introducir una columna desconocida y comprobar que el lote queda en cuarentena antes de publicar. Repetir con un campo personal y un PDF de prueba y verificar la salida saneada y el linaje. |
| 3 · Gold y conciliación | Modelar hechos y dimensiones en **dbt (`dbt-duckdb`)**, escribir las particiones **Parquet** de Gold en Blob y registrar las versiones candidatas en PostgreSQL. Reconciliar pedidos, devoluciones, costos y asientos al grano y moneda acordados. | Finanzas o el dueño del indicador coteja el cierre con su contabilidad, documenta las diferencias y aprueba la versión. Mantener la versión previa publicada en PostgreSQL si la diferencia excede la tolerancia acordada. |
| 4 · Capa semántica | Publicar definiciones SQL versionadas que el worker Python consulta con **DuckDB** directamente sobre los Parquet de Gold autorizados en Blob, devolviendo fórmula, unidad, moneda, grano, corte, frescura y referencia de linaje desde PostgreSQL. | Tablero y consulta del especialista reproducen el cierre aprobado para la misma tienda, versión y corte. |
| 5 · Ontología y evidencia | Modelar el vocabulario ontológico y validar las invariantes de grafo de forma transaccional bloqueante (`graph_validator.py`) después de Silver/Gold antes de publicar grafos por corte en **PostgreSQL + Apache AGE (openCypher)** e indexar documentos saneados (`ontology.evidence_index`, FTS + `pg_trgm`) con procedencia `PROV-O`. | Una revisión sin evidencia o con fuga temporal bloquea la publicación con `ROLLBACK` automático. Un usuario autorizado puede navegar relaciones multi-salto y abrir el pasaje saneado al corte consultado. |
| 6 · Agente y aprobaciones | La API en FastAPI autoriza cada herramienta por tienda y rol. El worker ejecuta `Pydantic AI` con contratos tipados, Model Routing y **6 primitivas genéricas componibles** sobre la capa Gold (DuckDB), grafos Apache AGE y evidencia publicada. Registra propuestas para aprobación humana. | Probar un rol de Marketing sin acceso a Finanzas. Rechazar la consulta y registrar la denegación. Toda escritura comercial futura exige aprobación humana y una nueva comprobación de permisos y versión justo antes de ejecutarla. |
| 7 · Operación continua | Programar el job según la frecuencia acordada por fuente. Registrar última llegada, corte publicado, estado, rechazos y demora en PostgreSQL. Enviar alertas de fallo o retraso desde Azure Monitor al responsable de la fuente. | Aplazar un extracto hasta superar el umbral acordado y provocar un fallo de carga. Verificar las alertas, el último corte válido con su antigüedad visible y la recuperación al reprocesar el lote. |

## Límite de privacidad entre Bronze y Silver

- **Originales.** Solo las identidades del pipeline autorizadas para esa tienda pueden escribir o leer Bronze según su tarea. Los analistas y el agente acceden a vistas y evidencias saneadas. Las citas usan referencias opacas que la API resuelve según los permisos vigentes.
- **Datos estructurados.** Descartar nombres, correos, teléfonos y direcciones que el indicador no necesita. Cuando sea necesario enlazar compras del mismo cliente, generar una clave seudónima por tienda, por ejemplo con HMAC y una clave custodiada en Key Vault. Restringir esa clave de enlace a Silver y publicar en Gold los agregados necesarios. Cualquier correspondencia reversible requiere un almacén de PII separado y acceso específico.
- **Texto y documentos.** Redactar tickets, reseñas, pasajes y páginas de PDF antes de indexarlos o citarlos. Conservar el vínculo entre original y copia saneada en el catálogo restringido. Una extracción ilegible o una redacción dudosa queda en cuarentena para revisión.
- **Prueba de salida.** Inyectar identificadores ficticios reconocibles en columnas, texto y un PDF. Verificar que estén ausentes de Gold, vistas semánticas, ontología, citas, entradas del modelo y telemetría. Comprobar también los caminos de error y los mensajes de rechazo.

## Aislamiento y bitácora

La API resuelve la tienda desde la sesión de Entra ID y su membresía activa. Aplicar ese ámbito a filas en PostgreSQL, contenedores de Blob, secretos y trabajos en cola. Validar con dos tiendas que compartan un número de pedido y probar acceso cruzado por consulta, enlace de evidencia y reanudación de una conversación. Cada intento debe denegarse sin exponer el contenido de la otra tienda.

Por turno, conservar identificadores internos de actor y tienda, pregunta saneada, herramientas y evidencias consultadas, corte, versión de prompt/glosario y modelo, resultado, tokens y costo estimado. Combinar **Application Insights / Azure Monitor** (infraestructura y alertas) con **trazabilidad LLM** (p. ej. **Langfuse** / OpenTelemetry) para auditar ejecuciones del agente. Definir un presupuesto por ejecución y detenerla al alcanzar el límite. Registrar quién aprobó cada propuesta y qué versión aprobó. Antes de cambiar prompts, herramientas o modelos, repetir los casos de cifras conciliadas, citas por corte, aislamiento y denegación de acciones, y revisar las diferencias antes de publicar.
