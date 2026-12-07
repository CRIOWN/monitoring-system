$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$env:DOCKER_CONFIG = Join-Path $projectRoot ".docker-config-empty"
$requiredFiles = @(
    "compose.yml",
    "compose.agent.yml",
    ".env.example",
    ".env.agent.example",
    "alloy/central.alloy",
    "alloy/agent.alloy",
    "loki/loki.yml",
    "prometheus/prometheus.yml",
    "prometheus/agents.yml",
    "grafana/provisioning/datasources/datasources.yml",
    "grafana/provisioning/dashboards/dashboards.yml",
    "grafana/dashboards/log-explorer.json",
    "grafana/dashboards/stack-health.json",
    "README.md"
)

foreach ($relativePath in $requiredFiles) {
    $fullPath = Join-Path $projectRoot $relativePath
    if (-not (Test-Path -LiteralPath $fullPath -PathType Leaf)) {
        throw "Required file is missing: $relativePath"
    }
}

Push-Location $projectRoot
try {
    & docker compose --env-file .env.example -f compose.yml config --quiet
    if ($LASTEXITCODE -ne 0) {
        throw "Central Compose validation failed"
    }

    $centerConfig = docker compose --env-file .env.example -f compose.yml config --format json | ConvertFrom-Json
    foreach ($serviceName in @("loki", "alloy")) {
        if ($centerConfig.services.$serviceName.healthcheck.test[0] -ne "CMD") {
            throw "$serviceName must use an exec-form healthcheck without shell utilities"
        }
    }
    if (($centerConfig.services.prometheus.command -join " ") -match 'remote-write-receiver') {
        throw "Prometheus remote-write receiver must remain disabled"
    }
    if (-not $centerConfig.services.'docker-socket-proxy') {
        throw "Central Compose must include a Docker socket proxy"
    }
    if (($centerConfig.services.'docker-socket-proxy'.networks.PSObject.Properties.Name) -contains "monitoring") {
        throw "Central Docker socket proxy must not share the application monitoring network"
    }
    if (-not $centerConfig.services.'log-canary-central') {
        throw "Central Compose must include the end-to-end log canary"
    }
    if (($centerConfig.services.'log-canary-central'.networks.PSObject.Properties.Name) -notcontains "canary") {
        throw "Central log canary must have a Docker network endpoint"
    }
    if (($centerConfig.services.alloy.volumes.source -contains "/var/run/docker.sock")) {
        throw "Central Alloy must not mount the Docker socket directly"
    }
    $alloyEnv = ($centerConfig.services.alloy.environment | Out-String)
    if ($alloyEnv -notmatch 'MONITORING_EXTRA_CONTAINERS') {
        throw "Central Alloy must receive MONITORING_EXTRA_CONTAINERS"
    }

    & docker compose --env-file .env.agent.example -f compose.agent.yml config --quiet
    if ($LASTEXITCODE -ne 0) {
        throw "Agent Compose validation failed"
    }

    $agentConfig = docker compose --env-file .env.agent.example -f compose.agent.yml config --format json | ConvertFrom-Json
    if ($agentConfig.services.'alloy-agent'.healthcheck.test[0] -ne "CMD") {
        throw "alloy-agent must use an exec-form healthcheck without shell utilities"
    }
    if (-not $agentConfig.services.'docker-socket-proxy') {
        throw "Agent Compose must include a Docker socket proxy"
    }
    if ($agentConfig.services.'docker-socket-proxy'.ports) {
        throw "Agent Docker socket proxy must not publish a host port"
    }
    if (($agentConfig.services.'docker-socket-proxy'.networks.PSObject.Properties.Name) -contains "egress") {
        throw "Agent Docker socket proxy must remain on the isolated Docker API network"
    }
    if (($agentConfig.services.'log-canary-agent'.networks.PSObject.Properties.Name) -notcontains "canary") {
        throw "Agent Compose must include a networked end-to-end log canary"
    }
    $agentAlloyEnv = ($agentConfig.services.'alloy-agent'.environment | Out-String)
    if ($agentAlloyEnv -notmatch 'MONITORING_EXTRA_CONTAINERS') {
        throw "Agent Alloy must receive MONITORING_EXTRA_CONTAINERS"
    }

    $logDashboard = Get-Content -Raw "grafana/dashboards/log-explorer.json" | ConvertFrom-Json
    if ($logDashboard.panels[0].targets[0].expr -match '\|=\s+"\$\{search:doublequote\}"') {
        throw "Log Explorer must not double-quote the formatted search variable"
    }
    if ($logDashboard.panels[0].targets[0].expr -notmatch 'job="docker"') {
        throw "Log Explorer must include a non-empty Loki matcher job=`"docker`""
    }
    foreach ($variable in $logDashboard.templating.list | Where-Object { $_.includeAll }) {
        if ($variable.allValue -ne ".+") {
            throw "Log Explorer variable $($variable.name) must use allValue .+ so Loki All filters are valid"
        }
    }
    $healthDashboard = Get-Content -Raw "grafana/dashboards/stack-health.json" | ConvertFrom-Json
    $healthExpressions = $healthDashboard.panels.targets.expr -join " "
    if ($healthExpressions -notmatch 'service="log-canary-central"' -or $healthExpressions -notmatch 'service="log-canary-agent"') {
        throw "Stack health dashboard must verify central and per-Agent log heartbeats"
    }

    $lokiConfig = Get-Content -Raw "loki/loki.yml"
    if ($lokiConfig -notmatch 'selector:\s*''\{environment="prod"\}''[\s\S]*?period:\s*4320h') {
        throw "Production retention must be 180 days (4320h)"
    }
    if ($lokiConfig -notmatch 'selector:\s*''\{environment="test"\}''[\s\S]*?period:\s*720h') {
        throw "Test retention must be 30 days (720h)"
    }
    if ($lokiConfig -notmatch 'deletion_mode:\s*disabled') {
        throw "Loki manual deletion API must be disabled"
    }

    foreach ($alloyConfig in @("alloy/central.alloy", "alloy/agent.alloy")) {
        $content = Get-Content -Raw $alloyConfig
        if ($content -notmatch '__meta_docker_container_label_monitoring_logs') {
            throw "$alloyConfig does not enforce monitoring.logs discovery"
        }
        if ($content -notmatch 'regex\s*=\s*"true"') {
            throw "$alloyConfig does not require monitoring.logs=true"
        }
        if ($content -notmatch 'discovery\.docker "extra_named"') {
            throw "$alloyConfig must discover extra container names via Docker name filter"
        }
        if ($content -notmatch 'MONITORING_EXTRA_CONTAINERS') {
            throw "$alloyConfig must read extra container names from MONITORING_EXTRA_CONTAINERS"
        }
        if ($content -match 'prometheus\.remote_write') {
            throw "$alloyConfig must not push self-monitoring metrics"
        }
        if ($content -match 'unix:///var/run/docker\.sock') {
            throw "$alloyConfig must use the restricted Docker socket proxy"
        }
        if ($content -notmatch 'target_label\s*=\s*"compose_project"\s*\r?\n\s*replacement\s*=\s*"standalone"') {
            throw "$alloyConfig must provide a compose_project fallback"
        }
        if ($content -notmatch 'target_label\s*=\s*"project"\s*\r?\n\s*replacement\s*=\s*sys\.env\("MONITORING_PROJECT"\)') {
            throw "$alloyConfig must provide a project fallback"
        }
    }

    $prometheusConfig = Get-Content -Raw "prometheus/prometheus.yml"
    if ($prometheusConfig -notmatch 'job_name:\s*alloy-agent[\s\S]*?file_sd_configs:') {
        throw "Prometheus must actively scrape the Alloy Agent inventory"
    }

    Write-Host "All static verification checks passed."
}
finally {
    Pop-Location
}
