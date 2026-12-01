# PoC de Company Brain

Repositorio con materiales para la prueba de concepto de Company Brain del taller de Brumaveta, una marca ficticia de joyería. Los datos, documentos, empresas, pedidos y transacciones de la muestra son sintéticos.

## Empieza aquí

- [Índice de la PoC](./company-brain/README.md)
- [Demo y dataset sintético](./company-brain/demo/README.md)
- [Plan de implementación](./company-brain/plan-company-brain.html)
- [Arquitectura candidata en Azure](./company-brain/arquitectura-azure/README.md)
- [Preguntas de negocio y casos de prueba](./company-brain/demo/preguntas.md)

## Verificar el dataset

La demo requiere Python 3.11 o posterior. Desde la raíz del repositorio, ejecuta en PowerShell:

```powershell
python -B .\company-brain\demo\herramientas\verify_dataset.py .\company-brain\demo\dataset\brumaveta-raw.zip
```

La guía de la demo explica cómo extraer el archivo, recorrer los cortes de datos y regenerar y verificar el dataset.

## Estructura

```text
company-brain/
├── arquitectura-azure/   # Diagramas SVG (pipeline de datos y harness) y archivo editable
├── demo/                 # Dataset, documentos y herramientas Python
├── plan-company-brain.html
└── README.md             # Índice detallado de la PoC
```
