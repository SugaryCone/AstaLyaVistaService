[CmdletBinding()]
param([switch]$NoOpen)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$startExitCode = 1
Push-Location -LiteralPath $projectRoot
try {
    $dockerCommand = Get-Command docker -ErrorAction SilentlyContinue
    $docker = if ($dockerCommand) { $dockerCommand.Source } else { $null }
    if (-not $docker) {
        foreach ($candidate in @(
            (Join-Path $env:LOCALAPPDATA 'Programs\DockerDesktop\resources\bin\docker.exe'),
            'C:\Program Files\Docker\Docker\resources\bin\docker.exe'
        )) {
            if (Test-Path -LiteralPath $candidate) { $docker = $candidate; break }
        }
    }
    if (-not $docker) { throw 'Docker Desktop is not installed or its CLI was not found.' }

    Write-Host 'Running API and PostgreSQL tests before starting the application...'
    $testArguments = @(
        '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
        (Join-Path $PSScriptRoot 'Run-Tests.ps1'), '-Mode', 'Docker'
    )
    if ($NoOpen) { $testArguments += '-NoOpen' }
    & powershell.exe @testArguments
    $startExitCode = $LASTEXITCODE
    if ($startExitCode -ne 0) {
        Write-Host 'Tests or test environment failed. Application startup was not attempted.' -ForegroundColor Red
    } else {
        Write-Host 'Tests passed. Starting API, database and migrations...'
        & $docker compose -f (Join-Path $projectRoot 'compose.yaml') up --detach --build database-api
        $startExitCode = $LASTEXITCODE
        if ($startExitCode -ne 0) {
            Write-Host 'Application startup failed. See the Docker Compose output above.' -ForegroundColor Red
        } else {
            Write-Host 'Application start command completed. Use docker compose logs -f to check its logs.'
        }
    }
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    $startExitCode = 1
} finally {
    Pop-Location
}
exit $startExitCode
