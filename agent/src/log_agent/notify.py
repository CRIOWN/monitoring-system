"""出站通知端口。

Grafana webhook 是入站；分析完成后走这里出站。
本期只有打日志的实现。以后加钉钉时新建 Adapter，挂到同一调用点即可，
不必改分析流程，也不要新增「手动发通知」的 HTTP 接口。
"""

from __future__ import annotations

import logging
from typing import Optional, Protocol

from pydantic import BaseModel, Field

from log_agent.analyzer import AnalysisReport

logger = logging.getLogger(__name__)


class NotificationEvent(BaseModel):
    """一次分析结束后要发出的事件。resolved 告警不会走到这里。"""

    source: str
    fingerprint: str
    title: str
    labels: dict[str, str] = Field(default_factory=dict)
    # None 表示分析已跑完；否则是跳过原因：cooldown / no_selector
    skipped: Optional[str] = None
    report: Optional[AnalysisReport] = None


class NotificationPort(Protocol):
    """出站通知契约。实现里不要抛到 webhook 500，调用方会单独兜住。"""

    def notify(self, event: NotificationEvent) -> None: ...


class LogNotificationAdapter:
    """把通知写进 agent 日志。这是本期唯一实现。"""

    def notify(self, event: NotificationEvent) -> None:
        summary = ""
        if event.report is not None:
            summary = event.report.summary

        # 配置问题用 warning，方便运维扫日志；冷却跳过是正常行为，用 info。
        if event.skipped == "no_selector":
            logger.warning(
                "notify skipped=no_selector fingerprint=%s title=%s labels=%s",
                event.fingerprint,
                event.title,
                event.labels,
            )
            return

        logger.info(
            "notify source=%s fingerprint=%s title=%s skipped=%s summary=%s",
            event.source,
            event.fingerprint,
            event.title,
            event.skipped,
            summary,
        )
