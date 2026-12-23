# Starts a persistent local Postgres 17 container for development on port 55432.
#   pwsh scripts/db-up.ps1          # start (create + migrate + seed on first run)
#   pwsh scripts/db-up.ps1 -Reset   # recreate from scratch
param([switch]$Reset)

$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
$container = 'scope-to-revenue-postgres'
$volume = 'scope-to-revenue-pgdata'
$port = 55432
$db = 'scope_to_revenue'

docker info *> $null
if ($LASTEXITCODE -ne 0) {
    throw 'Docker daemon is not running. Start Docker Desktop and re-run this script.'
}

$existing = docker ps -a --filter "name=^/${container}$" --format '{{.Names}}'
if ($Reset -and $existing) {
    docker rm -f $container *> $null
    docker volume rm $volume *> $null
    $existing = $null
}

if (-not $existing) {
    docker volume create $volume *> $null
    docker run -d --name $container `
        -e POSTGRES_PASSWORD=postgres `
        -e POSTGRES_DB=$db `
        -p "${port}:5432" `
        -v "${volume}:/var/lib/postgresql/data" `
        postgres:17-alpine *> $null
    if ($LASTEXITCODE -ne 0) { throw 'failed to create Postgres container' }

    Write-Host '==> waiting for Postgres'
    $ready = $false
    for ($i = 0; $i -lt 60; $i++) {
        docker exec $container pg_isready -U postgres -d $db *> $null
        if ($LASTEXITCODE -eq 0) { $ready = $true; break }
        Start-Sleep -Seconds 1
    }
    if (-not $ready) { throw 'Postgres did not become ready' }

    docker exec $container rm -rf /work *> $null
    docker cp (Join-Path $root 'supabase') "${container}:/work"

    $migrations = Get-ChildItem (Join-Path $root 'supabase\migrations') -Filter '*.sql' | Sort-Object Name
    foreach ($migration in $migrations) {
        Write-Host "==> supabase/migrations/$($migration.Name)"
        docker exec $container psql -v ON_ERROR_STOP=1 -U postgres -d $db -f "/work/migrations/$($migration.Name)"
        if ($LASTEXITCODE -ne 0) { throw "migration failed: $($migration.Name)" }
    }
    Write-Host '==> supabase/seed.sql'
    docker exec $container psql -v ON_ERROR_STOP=1 -U postgres -d $db -f '/work/seed.sql'
    if ($LASTEXITCODE -ne 0) { throw 'seed failed' }

    # Separate database for DBOS workflow state (Step 5).
    docker exec $container psql -v ON_ERROR_STOP=1 -U postgres -d postgres -c 'create database dbos_system;' *> $null
} else {
    docker start $container *> $null
    if ($LASTEXITCODE -ne 0) { throw 'failed to start existing Postgres container' }
    Write-Host '==> existing container started (use -Reset to rebuild schema)'
}

Write-Host "DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:$port/$db"
Write-Host "DBOS_SYSTEM_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:$port/dbos_system"
