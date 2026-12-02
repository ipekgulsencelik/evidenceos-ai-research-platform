$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
Write-Host "Check .env for local-only settings before continuing."

# Resolve a published host port the same way Docker Compose does: a variable
# set in the shell wins over .env, and compose.yaml supplies the default.
function Get-HostPort([string] $Name, [string] $Default) {
    $value = [Environment]::GetEnvironmentVariable($Name)
    if (-not $value) {
        $line = Get-Content .env |
            Where-Object { $_ -match "^\s*$Name\s*=" } |
            Select-Object -Last 1
        if ($line) {
            $value = ($line -split "=", 2)[1] -replace "\s+#.*$", ""
            $value = $value.Trim().Trim([char[]]@('"', "'"))
        }
    }
    if (-not $value) { $value = $Default }
    if ($value -notmatch "^\d{1,5}$") {
        throw "$Name must be a port number, got '$value'."
    }
    return $value
}

$apiPort = Get-HostPort "EVIDENCEOS_API_HOST_PORT" "8001"
$webPort = Get-HostPort "EVIDENCEOS_WEB_HOST_PORT" "3001"

docker compose up --build -d
if ($LASTEXITCODE -ne 0) { throw "Docker Compose failed." }
docker compose ps

$health = "http://localhost:$apiPort/api/v1/health/live"
for ($attempt = 1; ; $attempt++) {
    try {
        Invoke-RestMethod -Uri $health -TimeoutSec 5 | Out-Null
        break
    } catch {
        if ($attempt -ge 30) {
            throw "API did not become live at $health within 60 seconds: $_"
        }
        Start-Sleep -Seconds 2
    }
}
Write-Host "API is live:    $health"
Write-Host "Research UI:    http://localhost:$webPort"
Write-Host "API docs:       http://localhost:$apiPort/docs"
