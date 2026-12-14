<#
.SYNOPSIS
    Arranque determinista del PoC Ecommerce Ontology (Taller Brumaveta) en Windows/PowerShell.
.DESCRIPTION
    Verifica prerrequisitos, crea .env si falta, instala dependencias con uv, construye imagenes locales
    con podman build (evitando el bug de subrutas de podman-compose en Windows), espera a que PostgreSQL
    este realmente listo antes de crear la base 'langfuse' (eliminando condiciones de carrera), levanta
    los contenedores, corre el pipeline run-all, ejecuta pytest y lanza doctor.
.EXAMPLE
    .\scripts\bootstrap.ps1
    .\scripts\bootstrap.ps1 -WithLangfuse
    .\scripts\bootstrap.ps1 -WithLangfuse -ResetLangfuse
    .\scripts\bootstrap.ps1 -WithLangfuse -SkipBuild -SkipTests
#>
[CmdletBinding()]
param(
    [switch]$WithLangfuse,
    [switch]$ResetLangfuse,
    [switch]$SkipBuild,
    [switch]$SkipPipeline,
    [switch]$SkipTests,
    [switch]$UseDocker
)

$ErrorActionPreference = "Stop"

function Write-Step([string]$Msg) {
    Write-Host ""
    Write-Host "==> $Msg" -ForegroundColor Cyan
}

function Assert-LastExit([string]$Context) {
    if ($LASTEXITCODE -ne 0) {
        throw "Fallo en '$Context' (exit code $LASTEXITCODE)."
    }
}

function Wait-Http200([string]$Url, [int]$TimeoutSeconds = 90) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $resp = Invoke-WebRequest -UseBasicParsing -Uri $Url -TimeoutSec 4
            if ($resp.StatusCode -eq 200) {
                return $true
            }
        } catch {
            Start-Sleep -Seconds 2
        }
    }
    return $false
}

# 1. Resolver carpeta app y asegurar PATHs comunes en Windows
$AppDir = Split-Path -Parent $PSScriptRoot
Set-Location $AppDir

$ExtraPaths = @(
    "$env:LOCALAPPDATA\Programs\Podman",
    "$env:USERPROFILE\.local\bin"
)
foreach ($p in $ExtraPaths) {
    if ((Test-Path $p) -and ($env:PATH -notlike "*$p*")) {
        $env:PATH = "$p;$env:PATH"
    }
}

Write-Step "1/8 Verificando herramientas base (Python, uv, motor de contenedores)"
$pyCmd = Get-Command python -ErrorAction SilentlyContinue
$uvCmd = Get-Command uv -ErrorAction SilentlyContinue
if (-not $pyCmd) { throw "No se encontro 'python' en PATH. Instala Python 3.12+." }
if (-not $uvCmd) { throw "No se encontro 'uv' en PATH. Instala uv (winget install --id astral-sh.uv -e)." }
python --version; Assert-LastExit "python --version"
uv --version; Assert-LastExit "uv --version"

$Engine = if ($UseDocker) { "docker" } else { "podman" }
$engineCmd = Get-Command $Engine -ErrorAction SilentlyContinue
if (-not $engineCmd) {
    throw "No se encontro '$Engine' en PATH. Instala Podman (o usa -UseDocker si tienes Docker Desktop)."
}

if (-not $UseDocker) {
    $composeCmd = Get-Command podman-compose -ErrorAction SilentlyContinue
    if (-not $composeCmd) {
        throw "No se encontro 'podman-compose' (con guion). Instalalo con: uv tool install podman-compose"
    }
    podman info *> $null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Podman machine no responde; intentando 'podman machine start'..." -ForegroundColor Yellow
        podman machine start
        Assert-LastExit "podman machine start"
    }
} else {
    docker info *> $null
    Assert-LastExit "docker info"
}

Write-Step "2/8 Verificando dataset fuente y archivo .env"
python -B ..\demo\herramientas\verify_dataset.py ..\demo\dataset\brumaveta-raw.zip | Out-Null
Assert-LastExit "verify_dataset.py"

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Se creo .env desde .env.example (default LLM_PROVIDER=mock)." -ForegroundColor Yellow
    if ($WithLangfuse) {
        $envContent = Get-Content ".env" -Raw
        $envContent = $envContent -replace "(?m)^LANGFUSE_PUBLIC_KEY=.*$", "LANGFUSE_PUBLIC_KEY=pk-lf-ecom-ontology-brumaveta-local"
        $envContent = $envContent -replace "(?m)^LANGFUSE_SECRET_KEY=.*$", "LANGFUSE_SECRET_KEY=sk-lf-ecom-ontology-brumaveta-local"
        Set-Content -Path ".env" -Value $envContent -Encoding UTF8
        Write-Host "Se configuraron las llaves locales bootstrap de Langfuse v4 en .env." -ForegroundColor Yellow
    }
}

Write-Step "3/8 Sincronizando entorno Python (uv sync)"
uv sync
Assert-LastExit "uv sync"

if (-not $SkipBuild) {
    Write-Step "4/8 Construyendo imagenes locales ($Engine build)"
    & $Engine build -f services/pipeline/Dockerfile -t ecommerce-ontology-pipeline:local .
    Assert-LastExit "$Engine build pipeline"
    & $Engine build -f services/api/Dockerfile -t ecommerce-ontology-api:local .
    Assert-LastExit "$Engine build api"
    & $Engine build -f services/worker/Dockerfile -t ecommerce-ontology-worker:local .
    Assert-LastExit "$Engine build worker"
} else {
    Write-Step "4/8 Saltando build de imagenes (-SkipBuild)"
}

Write-Step "5/8 Levantando PostgreSQL y esperando a que este listo (evita condicion de carrera)"
if ($UseDocker) {
    docker compose -f compose.yaml up -d --no-build postgres azurite
} else {
    podman-compose -f compose.yaml up -d --no-build postgres azurite
}
Assert-LastExit "up postgres azurite"

$pgReady = $false
for ($i = 0; $i -lt 30; $i++) {
    & $Engine exec ecommerce-ontology-postgres psql -U ecommerce_ontology -d ecommerce_ontology -c "SELECT 1" *> $null
    if ($LASTEXITCODE -eq 0) {
        $pgReady = $true
        break
    }
    Start-Sleep -Seconds 2
}
if (-not $pgReady) {
    throw "PostgreSQL no quedo healthy tras 60 segundos."
}
Write-Host "PostgreSQL listo (pg_isready OK)." -ForegroundColor Green

if ($WithLangfuse) {
    Write-Step "6/8 Preparando base 'langfuse' y levantando stack base + Langfuse v4"
    if ($ResetLangfuse) {
        Write-Host "Reiniciando contenedores y volumenes de Langfuse (sin tocar datos del PoC)..." -ForegroundColor Yellow
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        $oldLf = @(
            "ecommerce-ontology-langfuse-web", "ecommerce-ontology-langfuse-worker",
            "ecommerce-ontology-langfuse-minio", "ecommerce-ontology-langfuse-redis",
            "ecommerce-ontology-langfuse-clickhouse"
        )
        foreach ($c in $oldLf) {
            & $Engine rm -f $c *> $null
        }
        $oldVols = @("app_langfuse_ch_data", "app_langfuse_ch_logs", "app_langfuse_redis_data", "app_langfuse_minio_data")
        foreach ($v in $oldVols) {
            & $Engine volume rm -f $v *> $null
        }
        $ErrorActionPreference = $prevEap
        & $Engine exec ecommerce-ontology-postgres psql -U ecommerce_ontology -d postgres -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = 'langfuse' AND pid <> pg_backend_pid();" -c "DROP DATABASE IF EXISTS langfuse;" | Out-Null
        Assert-LastExit "DROP DATABASE langfuse"
    }

    $dbRaw = & $Engine exec ecommerce-ontology-postgres psql -U ecommerce_ontology -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='langfuse'"
    Assert-LastExit "check database langfuse"
    $dbExists = ("$dbRaw").Trim()
    if ($dbExists -ne "1") {
        Write-Host "Creando base de datos 'langfuse' en ecommerce-ontology-postgres..."
        & $Engine exec ecommerce-ontology-postgres psql -U ecommerce_ontology -d postgres -c "CREATE DATABASE langfuse;" | Out-Null
        Assert-LastExit "CREATE DATABASE langfuse"
    } else {
        Write-Host "Base de datos 'langfuse' ya existe."
    }
    # Apache AGE shared_preload_libraries hook expects ag_catalog in every DB running DDL (e.g. Langfuse Prisma migrations)
    & $Engine exec ecommerce-ontology-postgres psql -U ecommerce_ontology -d langfuse -c "CREATE EXTENSION IF NOT EXISTS age;" | Out-Null
    Assert-LastExit "CREATE EXTENSION age in langfuse"

    if ($UseDocker) {
        docker compose -f compose.yaml -f compose.langfuse.yaml up -d --no-build
    } else {
        podman-compose -f compose.yaml -f compose.langfuse.yaml up -d --no-build
    }
    Assert-LastExit "compose up base + langfuse v4"
} else {
    Write-Step "6/8 Levantando stack base (Azurite + PostgreSQL + API + Worker)"
    if ($UseDocker) {
        docker compose -f compose.yaml up -d --no-build
    } else {
        podman-compose -f compose.yaml up -d --no-build
    }
    Assert-LastExit "compose up base"
}

Write-Host "Esperando salud HTTP de la API (http://127.0.0.1:8000/health)..."
if (-not (Wait-Http200 "http://127.0.0.1:8000/health" 90)) {
    throw "La API no respondio 200 en http://127.0.0.1:8000/health."
}
Write-Host "API healthy -> http://127.0.0.1:8000/" -ForegroundColor Green

if ($WithLangfuse) {
    Write-Host "Esperando salud HTTP de Langfuse v4 (http://127.0.0.1:3000/api/public/health)..."
    if (-not (Wait-Http200 "http://127.0.0.1:3000/api/public/health" 150)) {
        throw "Langfuse v4 no respondio 200 en http://127.0.0.1:3000/api/public/health."
    }
    Write-Host "Langfuse v4 healthy -> http://127.0.0.1:3000/" -ForegroundColor Green
}

if (-not $SkipPipeline) {
    Write-Step "7/8 Poblando Bronze -> Silver -> Gold -> Apache AGE + Validacion Bloqueante (run-all)"
    uv run python -m ecommerce_ontology_pipeline.cli run-all
    Assert-LastExit "pipeline run-all"
} else {
    Write-Step "7/8 Saltando pipeline run-all (-SkipPipeline)"
}

if (-not $SkipTests) {
    Write-Step "8/8 Ejecutando suite completa de pruebas (pytest) y diagnostico (doctor)"
    uv run pytest -v
    Assert-LastExit "pytest"
} else {
    Write-Step "8/8 Saltando pytest (-SkipTests) y ejecutando diagnostico (doctor)"
}

uv run python -m ecommerce_ontology_worker.cli doctor
Assert-LastExit "cli doctor"

Write-Host ""
Write-Host "LISTO. Interfaces activas:" -ForegroundColor Green
Write-Host "  - Demo Web + SSE:        http://127.0.0.1:8000/"
Write-Host "  - Grafo Ontologico:      http://127.0.0.1:8000/graph"
if ($WithLangfuse) {
    Write-Host "  - Langfuse v4 UI:        http://127.0.0.1:3000/"
}
Write-Host ""
Write-Host "Siguientes comandos recomendados:" -ForegroundColor Cyan
Write-Host "  - Correr experimento unificado (18 corridas A/B ambiguas con LLM real):"
Write-Host "    uv run python -m ecommerce_ontology_worker.cli run-experiment --provider anthropic --model claude-haiku-5-5"
Write-Host "  - Hacer una pregunta puntual:"
Write-Host "    uv run python -m ecommerce_ontology_worker.cli ask `"¿Cómo le fue a mi negocio este mes?`" --role Finanzas --cut 2026-11-23T18:30:00Z"
