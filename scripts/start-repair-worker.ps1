param([switch]$Foreground)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$agentRoot = Join-Path $projectRoot 'agent'
$pythonPath = Join-Path $agentRoot '.venv/Scripts/python.exe'
$runtimeRoot = Join-Path $projectRoot 'data'
if (!(Test-Path -LiteralPath $pythonPath)) { throw '请先安装 agent/.venv 中的后端依赖。' }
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
$env:PYTHONUNBUFFERED = '1'
$env:PYTHONUTF8 = '1'
if ($Foreground) {
    Push-Location $agentRoot
    try { & $pythonPath -m log_agent.repair.worker } finally { Pop-Location }
    return
}
$pidFile = Join-Path $runtimeRoot 'repair-worker.pid'
if (Test-Path -LiteralPath $pidFile) {
    $savedPid = 0
    if ([int]::TryParse((Get-Content -LiteralPath $pidFile -Raw).Trim(), [ref]$savedPid)) {
        $savedProcess = Get-CimInstance Win32_Process -Filter "ProcessId=$savedPid" -ErrorAction SilentlyContinue
        if ($savedProcess -and $savedProcess.CommandLine -match 'log_agent\.repair\.worker') {
            Write-Output "复用修复后台，PID: $savedPid"
            return
        }
    }
}
$workerProcess = Start-Process -FilePath $pythonPath -ArgumentList @('-m', 'log_agent.repair.worker') -WorkingDirectory $agentRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $runtimeRoot 'repair-worker.stdout.log') -RedirectStandardError (Join-Path $runtimeRoot 'repair-worker.stderr.log') -PassThru
Set-Content -LiteralPath $pidFile -Value $workerProcess.Id
Write-Output "修复后台已启动，PID: $($workerProcess.Id)"
Write-Output '任务页面：http://127.0.0.1:5173/repairs'
