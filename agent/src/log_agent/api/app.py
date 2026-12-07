"""日志智能体 HTTP 入口：查询、手动分析、Grafana webhook。不绑定具体 LLM 厂商。"""

from __future__ import annotations

import logging
import os
import sqlite3
from threading import RLock
from typing import Optional

from fastapi import FastAPI, Header, HTTPException

from llm_client import LlmClient, LlmError
from log_agent import AnalysisError, LogAnalyzer
from log_agent.alert_store import SqliteAlertStore, default_alert_db_path
from log_agent.alerts import AlertService, AlertSettings, AlertStore, GrafanaHandleResponse
from log_agent.llm_settings import (
    LlmSettingsError,
    LlmSettingsUpdate,
    llm_key_configured,
    public_view,
    resolve_config,
    save_settings,
)
from log_agent.mailer import maybe_send_analysis_mail
from log_agent.grafana_settings import GrafanaSettingsError, GrafanaUpdate, normalize_url, probe_connections
from log_agent.notify import LogNotificationAdapter
from log_agent.runtime_settings import (
    CodeLookupUpdate,
    DatabaseCodeLookup,
    MailUpdate,
    RuntimeSettingsStore,
    SettingsError,
)
from log_query import LogQueryError, LogQueryRequest
from log_query.timeutil import parse_time_to_ns
from log_query.labels import build_project_labels
from log_query.loki import LokiLogQueryAdapter
from log_query.overview import ALLOWED_WINDOWS, build_project_overview
from log_agent.repair.api import router as repair_router
from log_agent.repair.service import RepairService, public_task
from log_agent.repair.store import RepairStore
from log_agent.api.management import ManagementGuard
from log_agent.repair.management_api import management_router

logger = logging.getLogger(__name__)


class AnalyzeHttpRequest(LogQueryRequest):
    log_text: Optional[str] = None
    question: Optional[str] = None
    # 项目/服务可仅用于归属、通知和源码定位，选中或粘贴日志时不再追加查询。
    query_loki: bool = True


def create_app(
    *,
    log_query_port=None,
    llm_client=None,
    notifier=None,
    code_lookup=None,
    alert_settings=None,
    alert_service=None,
) -> FastAPI:
    """测试可注入 port / llm / notifier；生产环境从环境变量惰性创建。"""
    app = FastAPI(title="monitoring-system log agent", version="0.2.0")
    app.add_middleware(ManagementGuard)
    app.include_router(management_router())
    app.state.connection_lock = RLock()
    app.state.log_query_port = log_query_port
    app.state.llm_client = llm_client
    app.state.notifier = notifier
    app.state.code_lookup = code_lookup
    app.state.alert_settings = alert_settings
    app.state.alert_service = alert_service

    if log_query_port is None and not os.environ.get("LOKI_URL", "").strip():
        logger.info("Loki settings will be resolved from saved configuration or environment on first query")
    if llm_client is None and not llm_key_configured():
        logger.error("LLM_API_KEY is not configured; /api/logs/analyze will fail until it is set")

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    @app.get('/api/management/status')
    def management_status():
        return {'token_required':bool(os.environ.get('MANAGEMENT_TOKEN',''))}

    @app.post("/api/logs/query")
    def query_logs(body: LogQueryRequest):
        _reject_bad_severity(body)
        if not body.has_stream_selector():
            raise HTTPException(
                status_code=400,
                detail="at least one stream selector is required (environment/service/host/project/container)",
            )
        port = _resolve_log_query_port(app)
        try:
            return port.query(body)
        except LogQueryError as exc:
            logger.warning("log query failed: %s", exc)
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/api/logs/analyze")
    def analyze_logs(body: AnalyzeHttpRequest):
        _reject_bad_severity(body)
        pasted = (body.log_text or "").strip()
        query_loki = body.query_loki and body.has_stream_selector()
        if not pasted and not query_loki:
            raise HTTPException(
                status_code=400,
                detail="provide log_text or at least one stream selector",
            )
        analyzer = LogAnalyzer(
            llm=_resolve_llm_client(app),
            log_query_port=_resolve_log_query_port(app) if query_loki else None,
            code_lookup=_resolve_code_lookup(app),
            rules_provider=RepairService().rules,
        )
        query = body if query_loki else None
        try:
            report = analyzer.analyze(
                log_text=pasted or None, query=query, question=body.question,
                source_service=body.service,
                source_project=body.project,
            )
        except LogQueryError as exc:
            logger.warning("analyze log query failed: %s", exc)
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        except LlmError as exc:
            logger.warning("analyze llm failed: %s", exc)
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        except AnalysisError as exc:
            logger.warning("analyze parse failed: %s", exc)
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        maybe_send_analysis_mail(
            project=body.project,
            service=body.service,
            title=(body.question or "").strip() or "日志分析",
            report=report,
        )
        return report

    @app.get("/api/projects/labels")
    def project_labels(project: str = "", window: str = "", start: str = "", end: str = ""):
        if not project.strip():
            raise HTTPException(status_code=400, detail="project is required")
        port = _resolve_log_query_port(app)
        ranged = bool(start.strip() or end.strip())
        if ranged:
            if not start.strip() or not end.strip():
                raise HTTPException(status_code=400, detail="start and end must be provided together")
            try:
                parse_time_to_ns(start.strip())
                parse_time_to_ns(end.strip())
            except LogQueryError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        elif window not in ALLOWED_WINDOWS:
            raise HTTPException(status_code=400, detail="window must be 15m, 1h, or 6h")
        try:
            if ranged:
                return build_project_labels(port, project, start=start.strip(), end=end.strip())
            return build_project_labels(port, project, window)
        except LogQueryError as exc:
            logger.warning("project labels failed: %s", exc)
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.get("/api/projects/overview")
    def project_overview(window: str = "15m"):
        if window not in ALLOWED_WINDOWS:
            raise HTTPException(status_code=400, detail="window must be 15m, 1h, or 6h")
        port = _resolve_log_query_port(app)
        try:
            return build_project_overview(port, window)
        except LogQueryError as exc:
            logger.warning("project overview failed: %s", exc)
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.get("/api/settings/grafana")
    def get_grafana_settings():
        return _settings_store().grafana_view()

    @app.put("/api/settings/grafana")
    def put_grafana_settings(body: GrafanaUpdate):
        try:
            with app.state.connection_lock:
                store = _settings_store()
                previous = store.grafana_view()
                saved = store.save_grafana(body.grafana_url, body.loki_url)
                if saved["loki_url"] != previous["loki_url"]:
                    # 初始化与失效使用同一锁，防止旧客户端在保存之后重新写回缓存。
                    # 不关闭正在处理旧请求的共享客户端；后续请求创建新适配器。
                    app.state.log_query_port = None
                    app.state.alert_service = None
        except GrafanaSettingsError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except (OSError, sqlite3.Error) as exc:
            logger.error("save Grafana settings failed: %s", type(exc).__name__)
            raise HTTPException(status_code=500, detail="无法保存 Grafana 接入配置。") from exc
        return saved

    @app.post("/api/settings/grafana/test")
    def test_grafana_settings(body: GrafanaUpdate):
        try:
            return probe_connections(body)
        except GrafanaSettingsError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/settings/code-lookup")
    def get_code_lookup_settings():
        return _settings_store().code_lookup_view()

    @app.put("/api/settings/code-lookup")
    def put_code_lookup_settings(body: CodeLookupUpdate):
        """保存源码开关和目录。下一次分析直接读库，不用重启。"""
        try:
            return _settings_store().save_code_lookup(body.enabled, body.roots)
        except SettingsError as exc:
            logger.warning("save code lookup rejected: %s", exc)
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except OSError as exc:
            logger.error("save code lookup failed: %s", exc)
            raise HTTPException(status_code=500, detail="failed to save code lookup settings") from exc

    @app.get("/api/settings/mail")
    def get_mail_settings():
        return _settings_store().mail_view()

    @app.put("/api/settings/mail")
    def put_mail_settings(body: MailUpdate):
        """保存项目和收件邮箱。没配的项目分析完成后不发信。"""
        try:
            return _settings_store().save_mail(body.items)
        except SettingsError as exc:
            logger.warning("save project mail rejected: %s", exc)
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except OSError as exc:
            logger.error("save project mail failed: %s", exc)
            raise HTTPException(status_code=500, detail="failed to save mail settings") from exc

    @app.get("/api/settings/llm")
    def get_llm_settings():
        return public_view()

    @app.put("/api/settings/llm")
    def put_llm_settings(body: LlmSettingsUpdate):
        """保存模型配置，并丢掉缓存的客户端，让下一次分析读到新文件。"""
        try:
            saved = save_settings(body)
        except LlmSettingsError as exc:
            logger.warning("save llm settings rejected: %s", exc)
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except OSError as exc:
            logger.error("save llm settings failed: %s", exc)
            raise HTTPException(status_code=500, detail="failed to save llm settings") from exc
        app.state.llm_client = None
        # 告警分析在第一次 webhook 时把旧客户端绑死了，配置变了要一起拆掉。
        app.state.alert_service = None
        return saved

    @app.get("/api/alerts")
    def list_alerts(
        project: Optional[str] = None,
        start: Optional[str] = None,
        end: Optional[str] = None,
        keyword: Optional[str] = None,
        limit: int = 200,
    ):
        # 静态路径必须写在 /api/alerts/{fingerprint} 前面，否则 alerts 会被当成 fingerprint。
        if limit < 1 or limit > 500:
            raise HTTPException(status_code=400, detail="limit must be between 1 and 500")
        try:
            records = _resolve_alert_service(app, read_only=True).list_records(
                project,
                start=start,
                end=end,
                keyword=keyword,
                limit=limit,
            )
        except LogQueryError as exc:
            logger.warning("list alerts bad time: %s", exc)
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        tasks = RepairStore().list_tasks(project or '', limit=200)
        latest = {}
        for task in tasks:
            latest.setdefault((task['project'], task['fingerprint']), public_task(task))
        for record in records:
            record.repair_task = latest.get((record.labels.get('project',''), record.fingerprint))
        return {"items": records}

    @app.post("/api/alerts/grafana")
    def grafana_webhook(payload: dict, x_webhook_token: Optional[str] = Header(default=None)):
        """吃 Grafana 默认 webhook JSON。通知失败也返回 200，避免告警侧重试放大分析。"""
        service = _resolve_alert_service(app)
        expected = service.settings.webhook_token
        if expected and x_webhook_token != expected:
            raise HTTPException(status_code=401, detail="invalid webhook token")
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="webhook body must be an object")
        try:
            return service.handle_grafana(payload)
        except Exception as exc:
            logger.warning("grafana webhook failed: %s", exc)
            return GrafanaHandleResponse(results=[])

    @app.get("/api/alerts/{fingerprint}")
    def get_alert(fingerprint: str):
        record = _resolve_alert_service(app, read_only=True).get_record(fingerprint)
        if record is None:
            raise HTTPException(status_code=404, detail="alert fingerprint not found")
        tasks = RepairStore().list_tasks(record.labels.get('project',''), fingerprint, 1)
        record.repair_task = public_task(tasks[0]) if tasks else None
        return record

    def reanalyze_alert(fingerprint):
        service = _resolve_alert_service(app)
        record = service.get_record(fingerprint)
        if record is None:
            raise HTTPException(404, '告警不存在')
        payload = {'status':'firing','alerts':[{'status':'firing','fingerprint':fingerprint,
                   'labels':record.labels, 'startsAt':record.handled_at.isoformat()}]}
        return service.reanalyze_grafana(payload)

    app.include_router(repair_router(reanalyze_alert))
    return app


def _open_alert_store(settings: AlertSettings):
    """生产环境把报告写入 SQLite。文件打不开时退回内存，并打 error，避免接口起不来。"""
    history_max = _history_max()
    path = default_alert_db_path()
    try:
        store = SqliteAlertStore(path, max_size=history_max)
        logger.info("alert history path=%s max=%s", path, history_max)
        return store
    except Exception as exc:
        logger.error("alert sqlite open failed path=%s err=%s", path, exc)
        return AlertStore(max_size=settings.store_max)


def _history_max() -> int:
    raw = os.environ.get("ALERT_HISTORY_MAX", "").strip()
    if not raw:
        return 5000
    try:
        return max(1, int(raw))
    except ValueError:
        logger.warning("invalid ALERT_HISTORY_MAX=%s, fallback 5000", raw)
        return 5000


def _reject_bad_severity(body: LogQueryRequest) -> None:
    """级别只允许 error、warn 或省略。非法值在查 Loki 之前拒绝。"""
    if body.severity not in (None, "", "error", "warn"):
        raise HTTPException(status_code=400, detail="severity must be error or warn")


def _resolve_log_query_port(app: FastAPI):
    with app.state.connection_lock:
        return _resolve_log_query_port_locked(app)


def _resolve_log_query_port_locked(app: FastAPI):
    port = getattr(app.state, "log_query_port", None)
    if port is not None:
        return port
    try:
        loki_url = normalize_url(_settings_store().grafana_view()["loki_url"], "Loki")
    except GrafanaSettingsError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    port = LokiLogQueryAdapter(loki_url)
    app.state.log_query_port = port
    return port


def _resolve_llm_client(app: FastAPI):
    client = getattr(app.state, "llm_client", None)
    if client is not None:
        return client
    try:
        client = LlmClient(resolve_config())
    except LlmError as exc:
        logger.warning("llm client config missing: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    app.state.llm_client = client
    return client


def _settings_store() -> RuntimeSettingsStore:
    return RuntimeSettingsStore()


def _resolve_code_lookup(app: FastAPI):
    existing = getattr(app.state, "code_lookup", None)
    if existing is not None:
        return existing
    # 数据库查找每次读库，页面改完不用清缓存。
    lookup = DatabaseCodeLookup()
    app.state.code_lookup = lookup
    return lookup


def _resolve_alert_service(app: FastAPI, *, read_only: bool = False) -> AlertService:
    with app.state.connection_lock:
        return _resolve_alert_service_locked(app, read_only=read_only)


def _resolve_alert_service_locked(app: FastAPI, *, read_only: bool = False) -> AlertService:
    existing = getattr(app.state, "alert_service", None)
    if existing is not None:
        return existing
    settings = getattr(app.state, "alert_settings", None) or AlertSettings.from_env()
    notifier = getattr(app.state, "notifier", None) or LogNotificationAdapter()
    if read_only:
        # 历史只读路径不依赖模型或 Loki，不缓存此实例，避免 webhook 复用空分析器。
        return AlertService(
            analyzer=None,
            notifier=notifier,
            settings=settings,
            store=_open_alert_store(settings),
        )
    service = AlertService(
        analyzer=LogAnalyzer(
            llm=_resolve_llm_client(app),
            log_query_port=_resolve_log_query_port(app),
            code_lookup=_resolve_code_lookup(app),
            rules_provider=RepairService().rules,
        ),
        notifier=notifier,
        settings=settings,
        store=_open_alert_store(settings),
        repair_service=RepairService(),
    )
    app.state.alert_service = service
    return service


app = create_app()
