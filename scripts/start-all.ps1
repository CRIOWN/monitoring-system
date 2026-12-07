param(
    [ValidateRange(1, 65535)][int]$ApiPort = 8088,
    [ValidateRange(1, 65535)][int]$FrontendPort = 5173,
    [ValidateRange(30, 600)][int]$StartupTimeoutSeconds = 180,
    [switch]$NoBrowser,
    [switch]$CheckOnly
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$projectRoot = Split-Path -Parent $PSScriptRoot
$initialEnvironment = @{}
Get-ChildItem Env: | ForEach-Object { $initialEnvironment[$_.Name] = $_.Value }

function Get-DotEnv([string]$Path) {
    $values = @{}
    foreach ($line in (Get-Content -LiteralPath $Path -Encoding UTF8)) {
        if ($line -match '^\s*#' -or $line -notmatch '=') { continue }
        $key, $value = $line.Split('=', 2)
        $values[$key.Trim()] = $value.Trim().Trim('"').Trim("'")
    }
    return $values
}

function Get-ServicePort($Values, [string]$Name, [int]$Default) {
    $value = [Environment]::GetEnvironmentVariable($Name)
    if (!$value) { $value = $Values[$Name] }
    if (!$value) { return $Default }
    $number = 0
    if (![int]::TryParse($value, [ref]$number) -or $number -lt 1 -or $number -gt 65535) {
        throw "$Name 必须是 1–65535 之间的端口。"
    }
    return $number
}

function Test-DockerReady {
    $ErrorActionPreference = 'Continue'
    $kind = & docker info --format '{{.OSType}}' 2>$null
    if ($LASTEXITCODE -ne 0) { return $false }
    if ($kind -eq 'windows') { throw '请将 Docker Desktop 切换到 Linux 容器模式。' }
    return $kind -eq 'linux'
}

function Test-HttpReady([string]$Url) {
    try { return (Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2).StatusCode -eq 200 }
    catch { return $false }
}

function Wait-Ready([scriptblock]$Check, [string]$Name, [int]$Timeout = $StartupTimeoutSeconds) {
    $timer = [System.Diagnostics.Stopwatch]::StartNew()
    while ($timer.Elapsed.TotalSeconds -lt $Timeout) {
        if (& $Check) { return }
        Start-Sleep -Seconds 2
    }
    throw "$Name 在 $Timeout 秒内未就绪。请检查 Docker Desktop 或 data/ 下的启动日志。"
}

function Invoke-Compose([string[]]$ComposeArgs) {
    $ErrorActionPreference = 'Continue'
    & docker compose --env-file (Join-Path $projectRoot '.env') -f (Join-Path $projectRoot 'compose.yml') @ComposeArgs
    if ($LASTEXITCODE -ne 0) { throw "Docker Compose 执行失败，退出码：$LASTEXITCODE" }
}

Push-Location $projectRoot
try {
    Write-Host '[1/5] 检查本地依赖与配置'
    foreach ($command in @('docker', 'node')) {
        if (!(Get-Command $command -ErrorAction SilentlyContinue)) { throw "未找到 $command，请先按 README 安装依赖。" }
    }
    foreach ($required in @('agent/.venv/Scripts/python.exe', 'frontend/node_modules/vite/bin/vite.js', '.env')) {
        if (!(Test-Path -LiteralPath (Join-Path $projectRoot $required))) { throw "缺少 $required，请先完成 README 中的首次安装步骤。" }
    }
    $composeErrorPreference = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    & docker compose version --short
    $composeCode = $LASTEXITCODE
    $ErrorActionPreference = $composeErrorPreference
    if ($composeCode -ne 0) { throw '未找到 Docker Compose Plugin，请安装 Docker Desktop。' }
    $values = Get-DotEnv (Join-Path $projectRoot '.env')
    $lokiPort = Get-ServicePort $values 'LOKI_PORT' 3100
    $grafanaPort = Get-ServicePort $values 'GRAFANA_PORT' 3000
    $prometheusPort = Get-ServicePort $values 'PROMETHEUS_PORT' 9090
    $ports = @($ApiPort, $FrontendPort, $lokiPort, $grafanaPort, $prometheusPort)
    if (@($ports | Select-Object -Unique).Count -ne $ports.Count) { throw 'API、前端、Loki、Grafana、Prometheus 的端口不能重复。' }
    $password = [Environment]::GetEnvironmentVariable('GRAFANA_ADMIN_PASSWORD')
    if (!$password) { $password = $values['GRAFANA_ADMIN_PASSWORD'] }
    if (!$password -or $password -match '^(CHANGE_ME_BEFORE_START|replace-me|your-password)$') {
        throw '请先在 .env 中设置自己的 GRAFANA_ADMIN_PASSWORD。'
    }
    # 一键入口面向本机预览，覆盖当前启动的地址，不改写 .env。
    $env:MONITORING_BIND_ADDRESS = '127.0.0.1'
    $env:GRAFANA_ROOT_URL = "http://127.0.0.1:$grafanaPort"
    Invoke-Compose -ComposeArgs @('config', '--quiet')
    if ($CheckOnly) {
        Write-Host '预检查通过，未启动或修改服务。'
        Write-Host "前端 $FrontendPort / API $ApiPort / Loki $lokiPort / Grafana $grafanaPort"
        return
    }

    Write-Host '[2/5] 启动 Docker Desktop 并等待 Linux 引擎'
    if (!(Test-DockerReady)) {
        $desktop = Join-Path $env:ProgramFiles 'Docker/Docker/Docker Desktop.exe'
        if (!(Test-Path -LiteralPath $desktop)) { throw '未找到 Docker Desktop，请先安装并启动 Linux 容器引擎。' }
        if (!(Get-Process -Name 'Docker Desktop' -ErrorAction SilentlyContinue)) {
            Start-Process -FilePath $desktop -WindowStyle Hidden
        }
        Wait-Ready { Test-DockerReady } 'Docker Linux 引擎'
    }

    Write-Host '[3/5] 启动日志采集和观测服务'
    Invoke-Compose -ComposeArgs @('up', '-d')
    Wait-Ready { Test-HttpReady "http://127.0.0.1:$lokiPort/ready" } 'Loki'
    Wait-Ready { Test-HttpReady "http://127.0.0.1:$grafanaPort/api/health" } 'Grafana'

    Write-Host '[4/5] 启动或复用 API 和前端'
    if (Test-HttpReady "http://127.0.0.1:$ApiPort/api/health") {
        $schema = Invoke-RestMethod -Uri "http://127.0.0.1:$ApiPort/openapi.json" -TimeoutSec 3
        if ($schema.info.title -ne 'monitoring-system log agent') { throw "API 端口 $ApiPort 已被其他服务使用。" }
    }
    if (Test-HttpReady "http://127.0.0.1:$FrontendPort") {
        $page = Invoke-WebRequest -Uri "http://127.0.0.1:$FrontendPort" -UseBasicParsing -TimeoutSec 3
        # Windows PowerShell 5.1 may default to a legacy encoding for text/html without charset.
        $pageText = [System.Text.Encoding]::UTF8.GetString($page.RawContentStream.ToArray())
        if ($pageText -notmatch '日志观测台') { throw "前端端口 $FrontendPort 已被其他服务使用。" }
    }
    & (Join-Path $PSScriptRoot 'start-console.ps1') -NoBrowser -ApiPort $ApiPort -FrontendPort $FrontendPort -LokiUrl "http://127.0.0.1:$lokiPort" -GrafanaUrl "http://127.0.0.1:$grafanaPort"

    Write-Host '[5/5] 启动或复用修复后台'
    & (Join-Path $PSScriptRoot 'start-repair-worker.ps1')
    Wait-Ready {
        try {
            $managementHeaders = @{}
            if ($env:MANAGEMENT_TOKEN) { $managementHeaders['X-Management-Token'] = $env:MANAGEMENT_TOKEN }
            $state = Invoke-RestMethod -Uri "http://127.0.0.1:$ApiPort/api/settings/repairs" -Headers $managementHeaders -TimeoutSec 3
            return [bool]$state.worker.online
        } catch { return $false }
    } '修复后台' 30

    Write-Host ''
    Write-Host '全部服务已就绪，关闭此窗口后继续在后台运行。'
    Write-Host "操作台：http://127.0.0.1:$FrontendPort"
    Write-Host "Grafana：http://127.0.0.1:$grafanaPort"
    Write-Host '日志目录：data/console-*.log 和 data/repair-worker.*.log'
    if (!$NoBrowser) { Start-Process "http://127.0.0.1:$FrontendPort" }
}
catch {
    Write-Host ("启动失败：" + $_.Exception.Message) -ForegroundColor Red
    exit 1
}
finally {
    Pop-Location
    Get-ChildItem Env: | ForEach-Object {
        if (!$initialEnvironment.ContainsKey($_.Name)) { Remove-Item -LiteralPath ("Env:" + $_.Name) }
    }
    foreach ($key in $initialEnvironment.Keys) { [Environment]::SetEnvironmentVariable($key, $initialEnvironment[$key], 'Process') }
}
