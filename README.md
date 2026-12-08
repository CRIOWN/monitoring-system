# 自优化监控平台

平台把日志观测、故障研判和代码修复收成一条可审计的闭环。准入容器的标准输出进入 Loki；Grafana 告警触发取证；模型只解释已经取回的证据；高置信度代码缺陷交给本机编码 Agent，在隔离仓库里跑完必需测试，并核对远端提交之后，才推送新建的 `bugfix` 分支。

部署形态是可信内网中的自托管系统。操作台使用 Vue 3、TypeScript 与 Element Plus，接口使用 FastAPI；Grafana、Loki、Alloy 与 Prometheus 负责采集、存储和平台自身监控。日志检索不经过模型。分析、邮件和自动修复按项目单独启用。

| | |
| --- | --- |
| 作者 | criown |
| 仓库 | [GitHub](https://github.com/CRIOWN/monitoring-system) · [Gitee](https://gitee.com/CRI0WN/monitoring-system) |
| 许可 | [MIT License](LICENSE) |

## 运行原则

- **证据先于结论。** 查询、告警取证和分析都锚定原始日志。模型不改写 Loki 的返回；没有日志证据时不发送分析邮件。
- **修复默认关闭。** 启用前必须配齐仓库、基准分支、允许修改的路径和测试命令。测试失败、越界修改，或远端同名分支已经存在时，任务停止，不覆盖已有分支。
- **密钥留在部署边界。** 模型密钥和 Git 凭据创建后不回显。Git 密码只经一次性认证通道交给 Git，不写入仓库 URL、Git 配置或测试进程。
- **采集显式准入。** 只有打上采集标签，或列入额外容器名单的容器标准输出会进入中心。只写在容器内部文件里的日志不会被自动采集。

## 能力一览

| 功能 | 说明 |
| --- | --- |
| 项目总览 | 自动发现日志中的项目，汇总指定窗口的 ERROR/WARN 数量，查看最近告警 |
| 日志检索 | 按项目、时间、环境、服务、主机、关键词和 Trace ID 查询；支持自定义时间及 1–500 条结果 |
| 日志详情 | 查看完整多行日志、堆栈和标签，复制原文，选择显示列，导出 CSV |
| AI 故障分析 | 粘贴日志、选中日志或按条件查询取证，返回摘要、疑似原因、证据和建议 |
| 告警历史 | 接收 Grafana webhook，保存处理结果和分析报告；按项目、时间和关键词查询 |
| 接入配置 | 配置 Grafana、Loki 地址，分别测试服务健康，打开 Grafana |
| 模型配置 | 连接 OpenAI 兼容服务；密钥不回显，留空保存时沿用已有密钥 |
| 源码查找 | 可选地按服务名定位后端所在机器的 Java 源码，辅助分析堆栈 |
| 邮件通知 | 为项目配置收件邮箱，分析成功后通过已配置的 SMTP 发送报告 |
| 自动修复 | 区分业务拒绝与代码缺陷，按项目选择本地 Agent，测试通过后推送新建 bugfix 分支 |
| 私有仓库 | 按仓库加密保存 Git 用户名与密码/Token，创建后只可删除重建 |
| 本地 Agent | 管理 Codex、Cursor、ZCode、Claude Code、OpenCode 和自定义 CLI，检测并试跑 |
| 多主机采集 | 中心与远程 Alloy Agent 采集显式准入的容器日志，提供日志心跳和自身健康监控 |

总览指标由 Loki 聚合，日志页直方图仅表示本次返回结果的分布。告警处理结果不等于工单的确认/解决状态。本版本未实现工作台用户、角色和租户权限。

## 系统架构

```mermaid
flowchart LR
    Browser[浏览器] --> Frontend[Vue 操作台]
    Frontend -->|同源 /api| API[FastAPI]
    API --> Loki[Loki]
    API --> Model[可选：模型服务]
    API --> DB[(SQLite / 本地配置)]
    DB --> Worker[修复 Worker]
    Worker --> Agent[本地编码 Agent]
    Worker --> Git[测试通过后新建 Git 修复分支]
    API --> Mail[可选：SMTP]
    Docker[准入容器] --> Proxy[受限 Socket Proxy]
    Proxy --> Alloy[Alloy]
    Alloy --> Loki
    Loki --> Grafana[Grafana]
    Grafana -->|webhook| API
    Prometheus[Prometheus] --> Alloy
```

浏览器只到达操作台，操作台只到达 FastAPI。Loki、模型、数据库和 SMTP 都由 API 进程连接。开发环境使用 Vite 代理 `/api`，生产环境使用 Nginx 转发。修复不占用请求线程：Worker 从 SQLite 原子领取任务，在独立 clone 中调用已经选定的本地 Agent。

## 环境要求与端口

- 日志采集服务：Linux Docker Engine + Docker Compose Plugin；Windows 本地体验可使用 Docker Desktop 的 Linux 容器模式。
- Python：3.10 及以上，推荐 3.12。建议使用项目内虚拟环境。
- Node.js：20.15 及以上，推荐 22 LTS；前端使用 Vite 6，并提交依赖锁文件。
- Docker 服务与 API 需要网络互通；调用外部模型和 SMTP 时还需相应出口访问。

| 服务 | 默认端口 | 用途 |
| --- | --- | --- |
| Vue 开发服务 | 5173 | 日常开发与本机预览 |
| Vue 构建预览 | 4173 | 本机检查生产构建 |
| FastAPI | 8088 | 工作台 API 和 Grafana webhook |
| Grafana | 3000 | 仪表盘、日志探索、告警管理 |
| Loki | 3100 | 日志写入与检索 |
| Prometheus | 9090 | 日志系统自身监控 |
| 远程 Alloy Agent | 12345 | 供中心 Prometheus 抓取 |

Loki、API 和 Prometheus 不应直接暴露到公网。公开源码不代表应公开运行中的操作台；公网使用须在入口增加 HTTPS 和认证/授权。

## 安装手册：Windows 本地体验

已完成首次安装后，在仓库根目录双击 **`start.bat`** 即可一键启动：Docker Desktop → Loki/Grafana/Alloy/Prometheus → API 和前端 → 自动修复 worker，等待就绪后打开浏览器。重复运行会复用已启动的前后端与修复进程。此入口使用 `127.0.0.1` 供本机访问，不改写已有 `.env`。

也可以从 PowerShell 执行：

```powershell
.\scripts\start-all.ps1
# 只检查环境，不启动服务
.\scripts\start-all.ps1 -CheckOnly
# 启动全部服务但不打开浏览器
.\scripts\start-all.ps1 -NoBrowser
```

首次运行仍需按下述步骤安装依赖并准备 `.env`；入口不会自动安装软件或覆盖配置。启动错误会显示在窗口中，应用日志位于 `data/`。

先启动 Docker Desktop，确认使用 Linux 容器。以下命令在仓库根目录的 PowerShell 执行。

### 1. 下载代码并准备环境变量

```powershell
git clone https://github.com/CRIOWN/monitoring-system.git
# 或：git clone https://gitee.com/CRI0WN/monitoring-system.git
cd monitoring-system
Copy-Item .env.example .env
```

编辑 `.env`：将 `GRAFANA_ADMIN_PASSWORD` 改成独立强密码；本地预览保留 `MONITORING_BIND_ADDRESS=127.0.0.1` 和 `GRAFANA_ROOT_URL=http://127.0.0.1:3000`。`CHANGE_ME_BEFORE_START` 只是占位值。

### 2. 启动日志采集服务

```powershell
docker compose config --quiet
docker compose up -d
docker compose ps
```

首次运行需要下载镜像。等待 Grafana、Loki 和 Prometheus 就绪；配置校验型健康检查不能替代实际日志写入与检索验证。

### 3. 安装 Python 后端

```powershell
cd agent
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
cd ..
```

如未安装 Python 3.12，可将第一条命令改为 `python -m venv .venv`（需满足最低版本）。这些依赖只安装到 `agent/.venv`。

### 4. 安装前端并启动操作台

```powershell
cd frontend
npm ci
cd ..
.\scripts\start-console.ps1
```

打开 `http://127.0.0.1:5173`。脚本在后台启动/复用 API 和 Vue，日志写入被 Git 忽略的 `data/console-*.log`。它加载根目录 `.env` 和可选 `agent/.env`，默认连接本机 Loki。

连接远程中心时：

```powershell
.\scripts\start-console.ps1 -LokiUrl http://10.0.0.10:3100
```

也可在“系统设置 → Grafana 接入”保存地址。脚本复用已运行的 API；修改 Python 代码后需要重启对应进程。停止时按启动输出的 PID 停止本项目进程，不要批量结束其他 Python/Node 服务。

## 安装部署手册：Linux

### 1. 准备目录与依赖

准备 Python、Node.js、Docker Compose，并把仓库部署到专用目录，例如 `/opt/monitoring-system`。以下命令以当前部署用户执行；需要的目录访问权限由管理员预先设置。

```bash
cd /opt/monitoring-system
cp .env.example .env
# Grafana 默认以 UID 472 运行，首次启动前准备可写目录
sudo install -d -m 0750 -o 472 -g 0 grafana/data
# 编辑 .env：密码、内网绑定地址、Grafana 浏览器 URL、唯一主机名
docker compose config --quiet
docker compose up -d

python3 -m venv agent/.venv
agent/.venv/bin/python -m pip install --upgrade pip
agent/.venv/bin/python -m pip install -e ./agent

cd frontend
npm ci
npm run build
cd ..
```

根目录 `.env` 由 Docker Compose 使用；Python 进程需要显式加载所需环境变量，或使用下述 systemd 的 `EnvironmentFile`。不要把 `.env` 当作 shell 脚本执行。

### 2. 运行后端

本机调试可以先运行：

```bash
LOKI_URL=http://127.0.0.1:3100 agent/.venv/bin/uvicorn log_agent.api.app:app --host 127.0.0.1 --port 8088
```

长期运行可创建 systemd 服务（将 `monitoring` 换成已创建的专用系统用户）：

```ini
[Unit]
Description=Monitoring log agent API
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=simple
User=monitoring
WorkingDirectory=/opt/monitoring-system/agent
EnvironmentFile=/opt/monitoring-system/.env
EnvironmentFile=-/opt/monitoring-system/agent/.env
Environment=LOKI_URL=http://127.0.0.1:3100
ExecStart=/opt/monitoring-system/agent/.venv/bin/uvicorn log_agent.api.app:app --host 0.0.0.0 --port 8088
Restart=on-failure
RestartSec=5
UMask=0077

[Install]
WantedBy=multi-user.target
```

保存为 `/etc/systemd/system/monitoring-log-agent.service`，再执行：

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now monitoring-log-agent
sudo systemctl status monitoring-log-agent
```

这里监听宿主机地址，是为了让 Docker 中的 Grafana 通过 `host.docker.internal:8088` 发送 webhook。请用防火墙将 8088 限制为宿主机、容器网络或可信网段。若不使用容器 webhook，改为仅监听 `127.0.0.1`。

### 3. 部署前端

仓库提供前端 Nginx 镜像：

```bash
docker build -t monitoring-console ./frontend
docker run -d --name monitoring-console --restart unless-stopped \
  -p 127.0.0.1:8080:80 \
  --add-host host.docker.internal:host-gateway \
  monitoring-console
```

该镜像将 `/api` 转发到 `http://host.docker.internal:8088`。API 必须对该容器可达；若部署在另一台主机或同网容器中，修改 `frontend/nginx.conf` 的 `proxy_pass` 后重建镜像。

默认只开放宿主机本地 8080。远程验收可以通过 SSH 转发：

```bash
ssh -L 8080:127.0.0.1:8080 USER@SERVER
```

然后在本机打开 `http://127.0.0.1:8080`。团队长期访问应另行配置受认证保护的 HTTPS 反向代理。

## 配置说明

### 日志采集中心（根目录 `.env`）

| 参数 | 说明 |
| --- | --- |
| `MONITORING_BIND_ADDRESS` | 服务监听的宿主机地址。本机预览用 127.0.0.1；远程 Agent 写入时需可信内网地址 |
| `MONITORING_ENVIRONMENT` | 建议 `prod` 或 `test`，参与标签和日志保留策略 |
| `MONITORING_HOST` | 中心主机唯一名称 |
| `MONITORING_EXTRA_CONTAINERS` | 除显式标签外额外采集的容器名称，多个用 `|` 分隔，可留空 |
| `GRAFANA_ADMIN_USER` / `GRAFANA_ADMIN_PASSWORD` | Grafana 初始管理员账号及密码，首次启动前修改 |
| `GRAFANA_ROOT_URL` | 浏览器实际访问 Grafana 的 URL |
| `GRAFANA_PORT` / `LOKI_PORT` / `PROMETHEUS_PORT` | 映射到宿主机的端口 |
| `*_IMAGE` | 各组件镜像版本；验证兼容性后再升级 |
| `LOG_MAX_SIZE` / `LOG_MAX_FILE` | Docker 标准输出日志轮转 |

Grafana 已有数据目录时，修改初始管理员密码变量不会自动重置已有用户密码，应使用 Grafana 正式的账号管理流程。

### 工作台接入和模型

“系统设置”提供四个分组：

1. **Grafana 接入**：Grafana 根地址、Loki 根地址、连接测试、打开 Grafana。页面保存后优先使用 SQLite 配置；未保存时使用 `GRAFANA_URL` / `GRAFANA_ROOT_URL`、`LOKI_URL` 或本地默认地址。测试当前输入不会保存。该功能不会修改 Grafana 自身的数据源和告警规则。
2. **模型接口**：API 根地址（通常含 `/v1`）、模型名、密钥、1–300 秒超时。页面保存到 `data/llm.json`，完整配置优先于环境变量。密钥不回显，留空保存时沿用旧值。
3. **源码查找**：默认关闭且没有预设服务目录。开启后配置服务名和后端可读取的 Java 模块目录；容器部署时需自行只读挂载源码。
4. **通知邮箱**：默认没有收件人。按项目配置后，分析成功时发送报告。SMTP 凭据只从环境变量或本机 `.env` 读取。

后端支持的主要环境变量：

| 参数 | 说明 |
| --- | --- |
| `LOKI_URL` | Loki 根地址，不附加查询或写入 API 路径 |
| `GRAFANA_URL` | 浏览器访问 Grafana 的根地址 |
| `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` | OpenAI 兼容模型连接参数，启用 AI 分析时配置 |
| `LLM_TIMEOUT_SECONDS` | 模型超时，默认 60 秒 |
| `ALERT_DB_PATH` | SQLite 路径，默认根目录 `data/alerts.sqlite` |
| `LLM_SETTINGS_PATH` | 模型配置文件路径，默认根目录 `data/llm.json` |
| `ALERT_HISTORY_MAX` | 告警历史保留条数，默认 5000 |
| `ALERT_LOOKBACK` | 告警取证回溯时间，默认 `15m` |
| `ALERT_TEXT_CONTAINS` | 告警未指定时的正文过滤，默认 ERROR |
| `ALERT_ANALYZE_COOLDOWN_SECONDS` | 相同 fingerprint 的分析冷却时间，默认 600 秒 |
| `WEBHOOK_TOKEN` | 可选；非空时校验 Grafana webhook 的 `X-Webhook-Token` |

开发代理：在 `frontend/.env.local` 中设置 `AGENT_PROXY_TARGET` 可更改 API 目标。它只用于 Vite 服务端，不作为浏览器模型密钥配置。

### 邮件配置

手动分析报告邮件使用 SMTP SSL，默认端口 465。配置 `GRAFANA_SMTP_HOST`、`GRAFANA_SMTP_USER`、`GRAFANA_SMTP_PASSWORD`、`GRAFANA_SMTP_FROM_ADDRESS` 和可选 `GRAFANA_SMTP_FROM_NAME`。如需要 Grafana 自身发信，再设置 `GRAFANA_SMTP_ENABLED=true`。

模板不包含真实账号或收件邮箱。密码、邮箱授权码不得提交到 Git。

## 使用说明

### 1. 接入业务日志

业务应用应将日志写到 Docker 标准输出。给需要采集的服务添加标签：

```yaml
services:
  example-service:
    image: example/service:1.0.0
    labels:
      monitoring.logs: "true"
      monitoring.project: "example-app"
```

不方便重建容器时，可将其容器名加入 `MONITORING_EXTRA_CONTAINERS`，然后执行 `docker compose up -d alloy`。不满足准入条件的容器不采集；只写容器内部文件的日志不会自动被采集。

### 2. 查询与分析

进入项目后设置时间和筛选，查询日志。点击一行打开详情；选中一条或多条后点击“交给 AI 分析”。选中/粘贴模式只分析提供的证据，不追加查询当前日志；按条件查询模式会先从 Loki 取证。

当前服务端支持全部、ERROR、WARN 过滤。返回结果最多 500 条；页面会提示截断，可缩小时间范围继续查询。浏览器仅保存列显示偏好；临时选中的日志正文不会写入 URL 或 localStorage。

### 3. 接入自动告警

Grafana 预置示例规则和 `log-agent-webhook` 联系点，默认地址为 `http://host.docker.internal:8088/api/alerts/grafana`。在 Grafana 中按实际环境编辑规则、阈值和联系点；如配置了 `WEBHOOK_TOKEN`，同时添加相应请求头。

告警触发时，后端按标签和时间取证，执行冷却去重并保存报告。未配置模型时仍可查阅已有历史；新 AI 分析需要有效模型配置。打开历史告警的关联日志时，会围绕该记录时间定位，之后可自行调整窗口。

### 4. 部署远程采集 Agent

将 `compose.agent.yml`、`.env.agent.example` 和 `alloy/agent.alloy` 按原相对目录复制到业务服务器：

```bash
cp .env.agent.example .env.agent
# 编辑唯一主机名、环境、中心写入地址和 Agent 内网绑定地址
docker compose --env-file .env.agent -f compose.agent.yml config --quiet
docker compose --env-file .env.agent -f compose.agent.yml up -d
```

Agent 的 `LOKI_URL` 是写入地址，应含 `/loki/api/v1/push`，这与工作台填写的 Loki 根地址不同。中心通过 `prometheus/agents.yml` 注册远程 Agent，例如：

```yaml
- targets: ["10.0.0.21:12345"]
  labels:
    environment: prod
    host: app-server-01
    project: example-app
```

该文件默认 `[]`，文件发现会自动更新。只允许中心访问 Agent 的 12345 端口。

## 数据、备份与升级

- 工作台数据：根目录 `data/`，包含告警与配置 SQLite、模型配置文件等；模型密钥保存在本机文件中，需限制目录权限。
- 采集服务数据：`loki/data`、`grafana/data`、`prometheus/data`、`alloy/data`。这些运行数据不属于公开源码。
- 保留策略：prod 180 天、test 30 天、其他环境默认 30 天；实际清理受 compactor 周期影响，不保证到期立即删除。
- 升级前备份配置和数据；SQLite 文件应在 API 停止后备份。日志存储的一致性备份应暂停写入并停止相关服务后进行，并测试恢复。
- `docker compose stop` 保留数据。不要把删除数据目录或 `docker compose down -v` 当作普通升级步骤。

## 验证与排障

```powershell
# 前端单元测试、类型检查和生产构建
cd frontend
npm test
npm run build
cd ..

# 后端回归
cd agent
.\.venv\Scripts\python.exe -m pytest
cd ..

# Compose 和静态配置验证（需已安装 Docker CLI）
.\scripts\verify.ps1
```

Linux 测试前先在仓库根目录执行 `agent/.venv/bin/python -m pip install -e "./agent[dev]"`，再进入 `agent/` 执行 `.venv/bin/python -m pytest`。测试使用临时数据库，不应访问真实告警库或发送真实邮件。

常用检查：

```bash
docker compose ps
docker compose logs --tail=100 loki alloy grafana
curl -fsS http://127.0.0.1:8088/api/health
curl -fsS http://127.0.0.1:3100/ready
curl -fsS http://127.0.0.1:3000/api/health
```

| 现象 | 检查方向 |
| --- | --- |
| API 在线但没有项目 | 确认 Loki 地址、采集容器标签、Alloy 写入错误和日志时间范围 |
| Loki 健康测试 503 | 服务可能仍在启动；检查组件状态和日志后重试 |
| 页面查询失败 | 查看 API 返回错误；Docker 中的 `localhost` 指容器自身 |
| webhook 不到达 | Grafana 容器必须能访问宿主 API，核对监听地址、端口、防火墙和请求头 |
| 分析提示未配置模型 | 在模型配置页补齐接口、模型名和密钥 |
| 邮件未到达 | 核对项目收件人、SMTP SSL 参数和授权码；没有日志证据或跳过分析时不发邮件 |
| 修改环境变量没有生效 | 页面保存的配置优先；检查设置页配置来源及进程是否已重启 |

Windows 与 Linux 的真实网络、业务容器采集、模型供应商和 SMTP 环境各不相同；投入生产前应完成本地端到端验收。

## 自动修复

系统设置新增“自动修复”，按项目独立保存配置。先选择或新增与日志 `project` 标签一致的项目，再设置仓库地址、基准分支、Git 提交身份、允许修改的相对路径和必需测试命令。

例如，订单项目可从 `develop` 修复，计费项目可从 `main` 修复。每个任务会固定基准提交 SHA，创建 `bugfix/YYYYMMDD-任务编号` 分支。高置信度代码缺陷在项目启用后自动入队；业务拒绝、依赖/环境故障和证据不足分别显示分类及处理依据。测试通过并核对远端 SHA 后，任务才会显示“已推送”。远端同名分支存在或被其他任务抢先创建时会停止，禁止复用或覆盖。日期使用 UTC+8。

Git 提交者名称和邮箱是提交署名，不等于仓库登录凭据。私有仓库可以直接在 **系统设置 → Git 凭据** 新增登录身份：名称、完整 HTTPS 仓库地址、Git 用户名、密码或访问令牌。GitHub 等平台的 HTTPS Git 认证需要访问令牌；支持密码认证的自建 Git 服务可以填写密码。凭据身份需要读取仓库和创建修复分支的权限，仓库 URL 不填写 Token 或密码。

凭据创建后，页面和接口不回显密码或密文，没有编辑、更新或取回密码入口，只能删除后重新创建。在 **自动修复 → 选择项目 → 登录凭据** 绑定，绑定仓库地址必须一致。删除凭据后，引用项目不会静默切换到其他账户，后续 Git 操作会停止；更换时需重新选择新凭据。

Windows 默认使用当前部署账户的 DPAPI 加密；API 与 worker 必须使用同一 Windows 账户。Linux 使用 AES-GCM，需要在 API/worker 的服务环境或受保护的 `agent/.env` 中设置相同的 `GIT_CREDENTIAL_MASTER_KEY`，内容为 32 个随机字节的 Base64。可在部署机器生成后妥善保存：

```bash
python -c "import base64,secrets; print(base64.b64encode(secrets.token_bytes(32)).decode())"
```

主密钥与数据库分开保护，不能提交到 Git。不要直接更换已有凭据使用的主密钥；丢失原账户或主密钥时，只能删除凭据并重建。密码仅通过单次 Git 命令的临时认证通道提供，不写入仓库配置、URL 或进程参数；编码和测试子进程不继承该认证通道。静态加密不能隔离同一操作系统账户下的恶意代码，生产环境应使用专用部署账户，并限制可访问目录与仓库范围。

已有 SSH / 系统 Git 凭据管理器仍可使用，在项目中选择“使用部署账户的系统认证”。可以先在该账户下完成系统登录，例如：

```bash
git ls-remote https://github.com/YOUR_ORG/YOUR_REPO.git refs/heads/develop
```

“检查仓库与基准分支”使用项目选定的凭据，只验证读取及基准分支存在；实际推送时会再次验证写入结果。

### 本地 Agent 管理

**系统设置 → 本地 Agent** 支持扫描本机入口、手动登记、编辑、停用、删除、检测程序、隔离试跑和设置全局默认。运行 worker 的机器需要安装对应 CLI，并在相同部署账户下完成该工具自身的登录；仅安装图形编辑器不代表具有可后台执行的 CLI。

| 执行器 | 接入方式 |
| --- | --- |
| Codex | 官方 `codex` CLI，工作区写入模式 |
| Cursor | `cursor-agent` CLI，非交互输出、信任本次隔离工作目录，保持 sandbox 启用 |
| ZCode | `zcode` CLI，需支持 guarded 模式；模型在 ZCode 自身配置中选择 |
| Claude Code | `claude` CLI，非交互模式与文件读写工具权限 |
| OpenCode | `opencode` CLI，独立运行与文件编辑权限 |
| 自定义 CLI | 受信任的本机程序或脚本，参数每行一个，支持 `{workspace}`、`{prompt_file}` |

“检测程序”检查版本和必要参数；“隔离试跑”调用 Agent 在生成的样例目录写入一个指定文件，验证登录和编辑能力，可能产生模型调用费用。新建或修改的配置只有试跑通过后才可用于启用的项目。工具自动升级或入口文件改变后，需要重新检查及试跑；某个 CLI 不支持当前适配器参数时显示“需要配置”，不能当作可用执行器。

当前本机验收中，Codex 已通过真实文件写入和完整修复推送样例；Cursor 的 Windows 原生版本报告不支持 sandbox，因此保持“需要配置”，需在支持该隔离模式的 Linux/macOS 环境验证。ZCode、Claude Code、OpenCode 的参数协议有测试覆盖，但本机未安装，尚未做真实登录和写入验收。

内置适配器的权限参数固定，不允许附加参数覆盖。自定义 CLI 由管理员自行保证程序、参数和权限可信，不经过 shell 拼接；不要在管理页面填入模型密钥。CLI 的模型登录和密钥由工具自身管理。

在 **自动修复 → 选择项目 → 本地 Agent** 为项目单独选择，或使用全局默认。任务入队时固定 Agent 配置和程序信息，执行或推送前发现停用、删除或变更会转为待确认，不会悄悄换工具。未设置全局默认时保留已有系统 Codex 兼容入口。

### 管理访问与部署

管理接口默认只允许本机访问，并限制浏览器来源。需要远程管理时，在 API 与启动环境中设置足够随机的 `MANAGEMENT_TOKEN`，通过 HTTPS 反向代理访问；页面顶部“输入管理令牌”完成授权，令牌只保留在当前浏览器会话。设置令牌后，本机管理调用也需要请求头 `X-Management-Token`。

同源部署无需额外来源配置；前后端跨域时，使用 `MANAGEMENT_ALLOWED_ORIGINS` 显式列出允许的 HTTPS 来源，逗号分隔。反向代理只应信任受控代理传来的协议头，不能把内部 HTTP API 直接暴露公网。管理令牌不是多用户权限系统，授权管理员可以配置执行任意受信任的本地 CLI。现有一键启动脚本会自动携带环境中的令牌完成 worker 就绪检查。

测试命令每行一条，例如 `mvn test`、`npm test` 或 `python -m pytest`，每条都必须成功；含空格的路径使用引号。不支持 `&&` 或管道。命令从任务仓库根目录执行；依赖须预先安装，或明确配置相应验证命令。自动修复仅提交 UTF-8 文本，变更必须包含回归测试文件；Git 内容过滤导致提交与已测文件不一致时会转交人工确认。业务拒绝规则每行一个错误码、异常名或关键词，忽略大小写，按字面匹配；批量日志中独立的代码缺陷不会被另一条业务拒绝日志覆盖。

运行前需完成两项配置：系统设置中的 OpenAI 兼容模型接口用于分析与分类；同一部署账户下安装、登录并选择本地编码 Agent，用于修改代码。修复使用独立 clone，日志和源码证据会提交给所配置的模型/编码服务。编码进程和测试进程不继承 Git Token、分析模型密钥或桌面会话控制环境变量；本地 Agent 仍使用其自身登录配置。

Windows 后台启动：

```powershell
.\scripts\start-repair-worker.ps1
# 前台调试与停止：Ctrl+C
.\scripts\start-repair-worker.ps1 -Foreground
```

Linux 在后端环境中加载所需配置后运行：

```bash
cd agent
.venv/bin/python -m log_agent.repair.worker
```

长期部署时，按本文 API 的 systemd 方式创建独立 worker 服务，将 ExecStart 换为 `.venv/bin/python -m log_agent.repair.worker`，保持相同 WorkingDirectory、部署账户和 `ALERT_DB_PATH`。`REPAIR_WORKSPACE` 可指定任务 clone 目录，默认 `data/repairs/`，请限制权限并按需清理已结束任务目录。不要同时启动多个后台脚本实例；数据库会原子领取任务，重启后过期任务转为待确认。

修复任务页面可查看分类、基准提交、所用 Agent、变更文件、测试输出、完整提交说明和分支链接。Git 提交正文包含报错证据、分析原因、实际变更文件、Agent 修改说明、独立测试命令及退出码、任务编号和基准 SHA。提交只列实际验证过的修改，日志证据会截取和脱敏，避免把完整日志写入提交。

支持取消尚未推送的任务、按当前配置重试，以及从告警详情重新分析。测试失败、越界修改或配置变更会停止自动推送。项目自动修复默认关闭，仓库映射及测试配置完整后再启用。

## 隐私与安全说明

请阅读 [隐私说明](docs/PRIVACY.md) 和 [安全说明](SECURITY.md)。运行目录、真实 `.env`、密钥、数据库、日志和本机编辑器配置不纳入发布。启用模型分析后，选定日志和可选源码片段会发送到所配置的模型服务；配置邮件后，报告会发送给指定收件人。

## 目录、作者与许可证

`frontend/` 为操作台；`agent/` 为 API、日志分析和修复 Worker；`alloy/`、`loki/`、`grafana/`、`prometheus/` 为采集与观测配置；`scripts/` 为启动和验证脚本。

作者为 **criown**。同一份代码发布在 [GitHub](https://github.com/CRIOWN/monitoring-system) 和 [Gitee](https://gitee.com/CRI0WN/monitoring-system)。

本项目采用 [MIT License](LICENSE)。第三方组件及容器镜像保留各自许可证；发布本项目不改变 Grafana、Loki 等上游项目的许可证。界面交互参考 [OpenObserve](https://openobserve.ai/docs/user-guide/data-exploration/logs/)、[SigNoz](https://signoz.io/docs/userguide/logs_query_builder/) 和 [Grafana Explore](https://grafana.com/docs/grafana/latest/visualizations/explore/logs-integration/)，未移植这些平台的源码。
