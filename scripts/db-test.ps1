# Requires Docker. Starts an ephemeral Postgres 17 container, applies every
# migration, runs the seed twice, and runs the SQL schema tests.
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
$container = 'scope-to-revenue-db-test'
$port = 55432

function Invoke-Psql {
    param([string]$Path)
    Write-Host "==> $Path"
    docker exec $container psql -v ON_ERROR_STOP=1 -U postgres -d scope_to_revenue -f "/work/$Path"
    if ($LASTEXITCODE -ne 0) { throw "psql failed for $Path" }
}

docker info *> $null
if ($LASTEXITCODE -ne 0) {
    throw 'Docker daemon is not running. Start Docker Desktop and re-run this script.'
}

docker ps -a --filter "name=^/${container}$" --format '{{.Names}}' | ForEach-Object {
    if ($_ -eq $container) { docker rm -f $container *> $null }
}

$running = docker ps --filter "name=^/scope-to-revenue-postgres$" --format '{{.Names}}'
$hostPort = if ($running -eq 'scope-to-revenue-postgres') { 55439 } else { $port }

try {
    Write-Host '==> starting ephemeral Postgres container'
    docker run -d --name $container `
        -e POSTGRES_PASSWORD=postgres `
        -e POSTGRES_DB=scope_to_revenue `
        -p "${hostPort}:5432" `
        postgres:17-alpine *> $null
    if ($LASTEXITCODE -ne 0) { throw 'failed to start Postgres container' }

    $ready = $false
    for ($i = 0; $i -lt 60; $i++) {
        # psql (not just pg_isready) because the image briefly accepts
        # connections during initdb before restarting into the real server.
        docker exec $container psql -U postgres -d scope_to_revenue -c 'select 1' *> $null
        if ($LASTEXITCODE -eq 0) { $ready = $true; break }
        Start-Sleep -Seconds 1
    }
    if (-not $ready) { throw 'Postgres did not become ready' }
    Start-Sleep -Seconds 1

    # Create the parent first so the copy lands at /work/supabase (docker cp
    # copies a directory's contents directly into a non-existent destination).
    docker exec $container mkdir -p /work
    docker cp (Join-Path $root 'supabase') "${container}:/work/supabase"

    $migrations = Get-ChildItem (Join-Path $root 'supabase\migrations') -Filter '*.sql' | Sort-Object Name
    foreach ($migration in $migrations) {
        Invoke-Psql "supabase/migrations/$($migration.Name)"
    }
    Invoke-Psql 'supabase/seed.sql'
    Invoke-Psql 'supabase/seed.sql'
    Invoke-Psql 'supabase/tests/0001_schema_test.sql'
    Write-Host 'All database checks passed.'
} finally {
    docker rm -f $container *> $null
}
