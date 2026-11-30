[CmdletBinding()]
param(
    [ValidateSet('Memory', 'Docker')]
    [string]$Mode = 'Memory',
    [switch]$NoOpen
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$started = [DateTime]::UtcNow
$testExitCode = 1
$composeStarted = $false
$reportName = if ($Mode -eq 'Docker') { 'report-full.html' } else { 'report-memory.html' }
$reportPath = Join-Path $projectRoot ('.test-results\' + $reportName)
Push-Location -LiteralPath $projectRoot
try {
    if ($Mode -eq 'Memory') {
        $python = Join-Path $projectRoot '.venv\Scripts\python.exe'
        if (-not (Test-Path -LiteralPath $python)) {
            throw 'Create .venv with Python 3.13 and install requirements-test.txt first. See docs/testing.md.'
        }
        & $python -m pytest -v --html=.test-results/report-memory.html --self-contained-html --junitxml=.test-results/junit-memory.xml --cov=database-api --cov-branch --cov-report=term-missing --cov-report=html:.test-results/coverage-memory
        $testExitCode = $LASTEXITCODE
    } else {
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
        & $docker info --format '{{.ServerVersion}}'
        if ($LASTEXITCODE -ne 0) { throw 'Start Docker Desktop and wait for the engine to be ready.' }
        $composeStarted = $true
        & $docker compose -f compose.test.yaml up --build --abort-on-container-exit --exit-code-from tests tests
        $testExitCode = $LASTEXITCODE
    }
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    $testExitCode = 1
} finally {
    if ($composeStarted) {
        & $docker compose -f compose.test.yaml down --volumes
        if ($LASTEXITCODE -ne 0 -and $testExitCode -eq 0) { $testExitCode = 1 }
    }
    Pop-Location
}

if (Test-Path -LiteralPath $reportPath) {
    $report = Get-Item -LiteralPath $reportPath
    if ($report.LastWriteTimeUtc -ge $started) {
        Write-Host ('HTML report: ' + $reportPath)
        if (-not $NoOpen) { Start-Process -FilePath $reportPath }
    } else {
        Write-Host 'No fresh report was generated; an older report was not opened.' -ForegroundColor Yellow
    }
}
exit $testExitCode
