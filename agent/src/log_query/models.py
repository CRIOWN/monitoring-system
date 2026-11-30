"""日志查询契约。本模块不依赖 LLM。"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class LogQueryError(Exception):
    """查询参数非法或 Loki 调用失败。"""


class LogQueryRequest(BaseModel):
    environment: Optional[str] = None
    service: Optional[str] = None
    host: Optional[str] = None
    project: Optional[str] = None
    container: Optional[str] = None
    start: str = "now-15m"
    end: str = "now"
    text_contains: Optional[str] = None
    trace_id: Optional[str] = None
    # error / warn 对应日志里的 " ERROR " / " WARN "。空表示不按级别过滤。
    severity: Optional[str] = None
    limit: int = Field(default=100, ge=1, le=500)

    def has_stream_selector(self) -> bool:
        return any(
            _filled(value)
            for value in (
                self.environment,
                self.service,
                self.host,
                self.project,
                self.container,
            )
        )


class LogLine(BaseModel):
    timestamp: str
    service: Optional[str] = None
    host: Optional[str] = None
    environment: Optional[str] = None
    message: str
    trace_id: Optional[str] = None
    # 从 logback 行里拆出来，拆不到就为空。页面用它们做分类列。
    level: Optional[str] = None
    thread: Optional[str] = None
    logger: Optional[str] = None
    labels: dict[str, str] = Field(default_factory=dict)


class LogQueryResult(BaseModel):
    lines: list[LogLine]
    truncated: bool = False


class ProjectCount(BaseModel):
    """一个项目在时间窗内的 ERROR / WARN 条数。"""

    project: str
    error_count: int = 0
    warn_count: int = 0


class ProjectOverview(BaseModel):
    window: str
    items: list[ProjectCount] = Field(default_factory=list)


class ProjectLabels(BaseModel):
    """一个项目在时间窗内出现过的环境、服务、主机。"""

    project: str
    window: str
    environments: list[str] = Field(default_factory=list)
    services: list[str] = Field(default_factory=list)
    hosts: list[str] = Field(default_factory=list)


def _filled(value: Optional[str]) -> bool:
    return bool(value and value.strip())
