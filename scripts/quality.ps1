$ErrorActionPreference = "Stop"
$composeFile = Join-Path $PSScriptRoot "..\docker-compose.test.yml"
$exitCode = 0

try {
    docker compose -f $composeFile build backend-tests frontend-tests
    if ($LASTEXITCODE -ne 0) { throw "Quality image build failed." }

    docker compose -f $composeFile up -d --wait postgres gateway redis
    if ($LASTEXITCODE -ne 0) { throw "Test dependencies did not become healthy." }

    docker compose -f $composeFile run --rm --no-deps backend-tests
    if ($LASTEXITCODE -ne 0) { throw "Backend quality checks failed." }

    docker compose -f $composeFile run --rm --no-deps frontend-tests
    if ($LASTEXITCODE -ne 0) { throw "Frontend quality checks failed." }
}
catch {
    Write-Error $_
    $exitCode = 1
}
finally {
    docker compose -f $composeFile down --volumes --remove-orphans
    if ($LASTEXITCODE -ne 0) { $exitCode = 1 }
}

exit $exitCode
