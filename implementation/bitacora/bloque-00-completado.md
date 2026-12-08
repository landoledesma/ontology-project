# Cierre del Bloque 0 · Prerrequisitos del entorno local

- **Fecha:** 2026-12-07
- **Responsable / Agente:** Antigravity (configuración inicial)
- **Estado:** COMPLETADO
- **Validación del bloque anterior:** N/A (bloque inicial)

## 1. Resumen de lo realizado
- Verificados **Python 3.12.2**, **`uv 0.13.9`**, **Git**, **WSL 2** y el dataset sintético `brumaveta-raw.zip`.
- Inicializada la máquina virtual WSL 2 de Podman (`podman-machine-default` con imagen `quay.io/podman/machine-os:6.2`).
- Instalado **`podman-compose 1.6.0`** vía `uv tool install podman-compose` y agregado `%USERPROFILE%\.local\bin` al PATH de usuario de Windows mediante `uv tool update-shell`.
- Validada la ejecución real de contenedores descargando y corriendo `docker.io/library/hello-world` en Podman.

## 2. Evidencia de pruebas y compuerta de aceptación (Gate 0)

```text
$ python -B .\demo\herramientas\verify_dataset.py .\demo\dataset\brumaveta-raw.zip
{"status": "valid", "files": 1641, "manifest_rows": 657784, "orders": 44577, ...}

$ podman-compose --version
podman version 6.2.0
podman-compose version 1.6.0

$ podman info --format "{{.Host.OS}} {{.Host.Arch}} {{.Version.Version}}"
linux amd64 6.2.1

$ podman run --rm docker.io/library/hello-world
Hello from Docker!
This message shows that your installation appears to be working correctly.
```

## 3. Checklist de criterios de aceptación de SPEC.md
- [x] `python --version` >= 3.11 (`3.12.2`) y `uv --version` (`0.13.9`) operativos.
- [x] `verify_dataset.py` devuelve `"status": "valid"`.
- [x] VM WSL 2 `podman-machine-default` en estado `Running`, `podman ps` y `podman run` funcionando.
- [x] `podman-compose --version` operativo (`1.6.0`).

## 4. Notas técnicas para el Bloque 1
- **Comando Compose recomendado:** usar **`podman-compose up -d`** (con guion). Desde subshells de Windows, `podman machine start` dejó `podman-machine-default` corriendo en WSL 2 (con `podman ps`, `podman info` y `podman run` funcionando sobre `ssh://user@127.0.0.1:62103`), pero el wrapper `podman compose` (con espacio) puede quejarse si `podman machine list` reporta estado `stopped`. Con `podman-compose` directo no existe ese bloqueo; además, al abrir **Podman Desktop** la máquina queda gestionada en segundo plano.
- **PATH en sesiones ya abiertas:** reiniciar Antigravity o PowerShell (o anteponer `$env:LOCALAPPDATA\Programs\Podman;$env:USERPROFILE\.local\bin` en `$env:PATH`) para invocar `podman` y `podman-compose` directamente.
- **Siguiente paso:** Bloque 1 listo para iniciar siguiendo [SPEC.md](../SPEC.md) y [PROMPTS.md](../PROMPTS.md).
