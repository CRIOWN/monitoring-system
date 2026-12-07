param(
    [int]$ApiPort = 8088,
    [int]$FrontendPort = 5173,
    [string]$LokiUrl = 'http://127.0.0.1:3100',
    [string]$GrafanaUrl = '',
    [switch]$NoBrowser
)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$agentRoot = Join-Path $projectRoot 'agent'
$frontendRoot = Join-Path $projectRoot 'frontend'
$pythonPath = Join-Path $agentRoot '.venv/Scripts/python.exe'
if (!(Test-Path -LiteralPath $pythonPath)) { throw '请先按 agent/README.md 创建虚拟环境并安装后端依赖。' }
if (!(Test-Path -LiteralPath (Join-Path $frontendRoot 'node_modules/vite/bin/vite.js'))) { throw '请先在 frontend 目录运行 npm ci。' }
$runtimeRoot = Join-Path $projectRoot 'data'
New-Item -ItemType Directory -Path $runtimeRoot -Force | Out-Null
foreach ($envPath in @((Join-Path $projectRoot '.env'), (Join-Path $agentRoot '.env'))) {
    if (Test-Path -LiteralPath $envPath) {
        Get-Content -LiteralPath $envPath -Encoding UTF8 | ForEach-Object {
            if ($_ -match '^\s*#' -or $_ -notmatch '=') { return }
            $key, $value = $_.Split('=', 2)
            Set-Item -Path "Env:$($key.Trim())" -Value $value.Trim().Trim('"').Trim("'")
        }
    }
}
$env:LOKI_URL = $LokiUrl.TrimEnd('/')
if ($GrafanaUrl) { $env:GRAFANA_URL = $GrafanaUrl.TrimEnd('/') }
$env:AGENT_PROXY_TARGET = "http://127.0.0.1:$ApiPort"
$env:PYTHONUNBUFFERED = '1'

function Test-HttpReady([string]$Url) {
    try { return (Invoke-WebRequest -Uri $Url -TimeoutSec 2 -UseBasicParsing).StatusCode -eq 200 } catch { return $false }
}

if (!(Test-HttpReady "http://127.0.0.1:$ApiPort/api/health")) {
    $apiProcess = Start-Process -FilePath $pythonPath -ArgumentList @('-m', 'uvicorn', 'log_agent.api.app:app', '--host', '127.0.0.1', '--port', $ApiPort) -WorkingDirectory $agentRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $runtimeRoot 'console-api.stdout.log') -RedirectStandardError (Join-Path $runtimeRoot 'console-api.stderr.log') -PassThru
    Write-Host "API 已启动，PID: $($apiProcess.Id)"
} else { Write-Host "复用 API：http://127.0.0.1:$ApiPort" }

if (!(Test-HttpReady "http://127.0.0.1:$FrontendPort")) {
    $nodePath = (Get-Command node -ErrorAction Stop).Source
    $frontProcess = Start-Process -FilePath $nodePath -ArgumentList @('node_modules/vite/bin/vite.js', '--host', '127.0.0.1', '--port', $FrontendPort, '--strictPort') -WorkingDirectory $frontendRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $runtimeRoot 'console-web.stdout.log') -RedirectStandardError (Join-Path $runtimeRoot 'console-web.stderr.log') -PassThru
    Write-Host "前端已启动，PID: $($frontProcess.Id)"
} else { Write-Host "复用前端：http://127.0.0.1:$FrontendPort" }

for ($attempt = 0; $attempt -lt 15; $attempt++) {
    if ((Test-HttpReady "http://127.0.0.1:$ApiPort/api/health") -and (Test-HttpReady "http://127.0.0.1:$FrontendPort")) {
        Write-Host "操作台：http://127.0.0.1:$FrontendPort"
        if (!$NoBrowser) { Start-Process "http://127.0.0.1:$FrontendPort" }
        return
    }
    Start-Sleep -Seconds 1
}
throw '服务未及时就绪，请查看 data/console-*.log。'
