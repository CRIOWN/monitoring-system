"""Grafana webhook：解析、映射查询、冷却去重、调用分析与通知。"""

from __future__ import annotations

import logging
import os
import re
import time
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from typing import Optional

from pydantic import BaseModel, Field

from log_agent.analyzer import AnalysisReport
from log_agent.notify import NotificationEvent
from log_query import LogQueryRequest
from log_query.timeutil import parse_time_to_ns

logger = logging.getLogger(__name__)

# 只认这些 label，与第一期查询契约对齐；agent 不解析 LogQL。
_STREAM_LABELS = ("environment", "service", "host", "project", "container")
_LOOKBACK_RE = re.compile(r"^(?:now-)?(\d+)([smhd])$")


class AlertSettings(BaseModel):
    """着火后怎么取证、去重。何时叫醒 agent 配在 Grafana 规则里。"""

    lookback: str = "15m"
    text_contains: str = "ERROR"
    cooldown_seconds: int = 600
    store_max: int = 100
    webhook_token: str = ""

    @classmethod
    def from_env(cls) -> "AlertSettings":
        return cls(
            lookback=_env_or("ALERT_LOOKBACK", "15m"),
            text_contains=_env_or("ALERT_TEXT_CONTAINS", "ERROR"),
            cooldown_seconds=_int_env("ALERT_ANALYZE_COOLDOWN_SECONDS", 600),
            store_max=_int_env("ALERT_STORE_MAX", 100),
            webhook_token=os.environ.get("WEBHOOK_TOKEN", "").strip(),
        )


class AlertRecord(BaseModel):
    """一次告警处理的完整结果，含分析报告。持久化存储会保留历史，而不是只写日志。"""

    fingerprint: str
    skipped: Optional[str] = None
    labels: dict[str, str] = Field(default_factory=dict)
    title: str
    report: Optional[AnalysisReport] = None
    handled_at: datetime
    repair_task: Optional[dict] = None


class AlertHandleResult(BaseModel):
    fingerprint: str
    skipped: Optional[str] = None
    labels: dict[str, str] = Field(default_factory=dict)
    title: str = ""
    report: Optional[AnalysisReport] = None


class GrafanaHandleResponse(BaseModel):
    results: list[AlertHandleResult] = Field(default_factory=list)


class AlertStore:
    """按 fingerprint 保留最近若干条，超出则丢掉最旧的。"""

    def __init__(self, max_size: int = 100):
        self._max_size = max(1, max_size)
        self._items: OrderedDict[str, object] = OrderedDict()

    def get(self, fingerprint: str):
        return self._items.get(fingerprint)

    def list_recent(self) -> list:
        """新写入的在前。调用方再过滤类型。"""
        return list(reversed(self._items.values()))

    def put(self, record) -> None:
        fingerprint = record.fingerprint
        if fingerprint in self._items:
            del self._items[fingerprint]
        self._items[fingerprint] = record
        while len(self._items) > self._max_size:
            self._items.popitem(last=False)


class AlertService:
    def __init__(self, *, analyzer, notifier, settings: AlertSettings, store: AlertStore, clock=None, repair_service=None):
        self._analyzer = analyzer
        self._notifier = notifier
        self._settings = settings
        self._store = store
        self._repair_service = repair_service
        # 测试可注入冻结时钟；生产默认 time.time
        self._clock = clock or time.time

    @property
    def settings(self) -> AlertSettings:
        return self._settings

    def get_record(self, fingerprint: str) -> Optional[AlertRecord]:
        record = self._store.get(fingerprint)
        return record if isinstance(record, AlertRecord) else None

    def list_records(
        self,
        project: Optional[str] = None,
        *,
        start: Optional[str] = None,
        end: Optional[str] = None,
        keyword: Optional[str] = None,
        limit: int = 200,
    ) -> list[AlertRecord]:
        """按项目、时间和关键字查历史告警。新的在前。

        start / end 用 now-7d 或 RFC3339。关键字匹配标题、标签、摘要和证据。
        """
        records = [item for item in self._store.list_recent() if isinstance(item, AlertRecord)]
        wanted = (project or "").strip()
        if wanted:
            records = [item for item in records if item.labels.get("project") == wanted]
        start_at = _parse_bound(start)
        end_at = _parse_bound(end)
        if start_at is not None:
            records = [item for item in records if _as_utc(item.handled_at) >= start_at]
        if end_at is not None:
            records = [item for item in records if _as_utc(item.handled_at) <= end_at]
        needle = (keyword or "").strip().lower()
        if needle:
            records = [item for item in records if needle in _alert_haystack(item)]
        size = 200 if limit is None else int(limit)
        size = min(max(size, 1), 500)
        return records[:size]

    def reanalyze_grafana(self, payload: dict) -> GrafanaHandleResponse:
        return self.handle_grafana(payload, force=True)

    def handle_grafana(self, payload: dict, *, force=False) -> GrafanaHandleResponse:
        alerts = payload.get("alerts") if isinstance(payload, dict) else None
        if not isinstance(alerts, list):
            logger.warning("grafana webhook missing alerts[]")
            return GrafanaHandleResponse(results=[])

        payload_status = str(payload.get("status") or "").lower()
        results: list[AlertHandleResult] = []
        for alert in alerts:
            if not isinstance(alert, dict):
                continue
            item = self._handle_one(payload_status, alert, force=force)
            if item is not None:
                results.append(item)
        return GrafanaHandleResponse(results=results)

    def _handle_one(self, payload_status: str, alert: dict, *, force=False) -> Optional[AlertHandleResult]:
        status = str(alert.get("status") or payload_status or "").lower()
        labels = _string_map(alert.get("labels"))
        title = labels.get("alertname") or "grafana-alert"
        fingerprint = str(alert.get("fingerprint") or "").strip()

        # resolved 只记日志，不分析、不通知、不覆盖已有报告。
        if status == "resolved":
            logger.info("grafana alert resolved fingerprint=%s title=%s", fingerprint, title)
            return None

        if not fingerprint:
            logger.warning("grafana alert missing fingerprint title=%s", title)
            return None

        now = float(self._clock())
        existing = self._store.get(fingerprint)
        if not force and existing is not None and _in_cooldown(existing, now, self._settings.cooldown_seconds):
            result = AlertHandleResult(
                fingerprint=fingerprint,
                skipped="cooldown",
                labels=getattr(existing, "labels", labels),
                title=getattr(existing, "title", title),
                report=getattr(existing, "report", None),
            )
            self._safe_notify(
                NotificationEvent(
                    source="grafana",
                    fingerprint=fingerprint,
                    title=result.title,
                    labels=result.labels,
                    skipped="cooldown",
                    report=result.report,
                )
            )
            return result

        query = self._to_query(alert, labels)
        if query is None:
            logger.warning(
                "grafana alert has no stream selector fingerprint=%s labels=%s",
                fingerprint,
                labels,
            )
            return self._finish(
                fingerprint=fingerprint,
                title=title,
                labels=labels,
                skipped="no_selector",
                report=None,
                now=now,
            )

        try:
            report = self._analyzer.analyze(
                log_text=None,
                query=query,
                question=_question(alert, title),
            )
            skipped = None
        except Exception as exc:
            # 单条失败不影响 webhook 整包 200，避免 Grafana 重试把分析放大。
            logger.warning("grafana analyze failed fingerprint=%s err=%s", fingerprint, exc)
            report = None
            skipped = "analyze_error"

        return self._finish(
            fingerprint=fingerprint,
            title=title,
            labels=labels,
            skipped=skipped,
            report=report,
            now=now,
        )

    def _to_query(self, alert: dict, labels: dict[str, str]) -> Optional[LogQueryRequest]:
        selectors = {key: labels[key] for key in _STREAM_LABELS if labels.get(key)}
        if not selectors:
            return None
        annotations = _string_map(alert.get("annotations"))
        text = (annotations.get("text_contains") or "").strip() or self._settings.text_contains
        start, end = _query_window(alert.get("startsAt"), self._settings.lookback, now=self._clock())
        return LogQueryRequest(start=start, end=end, text_contains=text, **selectors)

    def _finish(
        self,
        *,
        fingerprint: str,
        title: str,
        labels: dict[str, str],
        skipped: Optional[str],
        report: Optional[AnalysisReport],
        now: float,
    ) -> AlertHandleResult:
        record = AlertRecord(
            fingerprint=fingerprint,
            skipped=skipped,
            labels=labels,
            title=title,
            report=report,
            handled_at=datetime.fromtimestamp(now, tz=timezone.utc),
        )
        if self._repair_service is not None and hasattr(self._store, 'put_with_repair'):
            self._store.put_with_repair(record, lambda conn:self._repair_service.enqueue(record, connection=conn))
        else:
            self._store.put(record)
        if skipped is None:
            # 放在函数里，避免告警模块和邮件模块循环导入。
            from log_agent.mailer import maybe_send_analysis_mail

            maybe_send_analysis_mail(
                project=labels.get("project"),
                service=labels.get("service"),
                title=title,
                report=report,
            )
        result = AlertHandleResult(
            fingerprint=fingerprint,
            skipped=skipped,
            labels=labels,
            title=title,
            report=report,
        )
        self._safe_notify(
            NotificationEvent(
                source="grafana",
                fingerprint=fingerprint,
                title=title,
                labels=labels,
                skipped=skipped,
                report=report,
            )
        )
        return result

    def _safe_notify(self, event: NotificationEvent) -> None:
        try:
            self._notifier.notify(event)
        except Exception as exc:
            logger.warning("notify failed fingerprint=%s err=%s", event.fingerprint, exc)


def _query_window(starts_at, lookback: str, *, now: float) -> tuple[str, str]:
    """startsAt 往前 lookback，右边界为当前时刻。"""
    end_dt = datetime.fromtimestamp(float(now), tz=timezone.utc)
    delta = _lookback_delta(lookback)
    if starts_at:
        try:
            start_ns = parse_time_to_ns(str(starts_at), now=now)
            start_dt = datetime.fromtimestamp(start_ns / 1_000_000_000, tz=timezone.utc) - delta
        except Exception as exc:
            logger.warning("grafana startsAt unusable value=%s err=%s", starts_at, exc)
            start_dt = end_dt - delta
    else:
        start_dt = end_dt - delta
    return _rfc3339(start_dt), _rfc3339(end_dt)


def _lookback_delta(lookback: str) -> timedelta:
    raw = (lookback or "").strip() or "15m"
    matched = _LOOKBACK_RE.match(raw)
    if not matched:
        logger.warning("invalid ALERT_LOOKBACK=%s, fallback 15m", lookback)
        return timedelta(minutes=15)
    amount, unit = matched.groups()
    multipliers = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    return timedelta(seconds=int(amount) * multipliers[unit])


def _in_cooldown(record, now: float, cooldown_seconds: int) -> bool:
    handled = getattr(record, "handled_at", None)
    if handled is None:
        return False
    if isinstance(handled, datetime):
        handled_ts = handled.timestamp()
    else:
        return False
    return (now - handled_ts) < cooldown_seconds


def _question(alert: dict, title: str) -> str:
    annotations = _string_map(alert.get("annotations"))
    summary = (annotations.get("summary") or "").strip()
    if summary:
        return f"分析 Grafana 告警 {title}：{summary}"
    return f"分析 Grafana 告警 {title}"


def _string_map(value) -> dict[str, str]:
    if not isinstance(value, dict):
        return {}
    out: dict[str, str] = {}
    for key, item in value.items():
        if item is None:
            continue
        text = str(item).strip()
        if text:
            out[str(key)] = text
    return out


def _parse_bound(value: Optional[str]) -> Optional[datetime]:
    raw = (value or "").strip()
    if not raw:
        return None
    nanos = parse_time_to_ns(raw)
    return datetime.fromtimestamp(nanos / 1_000_000_000, tz=timezone.utc)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _alert_haystack(record: AlertRecord) -> str:
    parts = [record.title or "", record.skipped or "", record.fingerprint or ""]
    parts.extend(record.labels.values())
    report = record.report
    if report is not None:
        parts.append(report.summary or "")
        parts.append(report.suspected_cause or "")
        parts.extend(report.evidence or [])
        parts.extend(report.recommendations or [])
    return "\n".join(parts).lower()


def _rfc3339(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _env_or(name: str, default: str) -> str:
    return os.environ.get(name, default).strip() or default


def _int_env(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        logger.warning("invalid %s=%s, fallback %s", name, raw, default)
        return default
