"""按项目列出环境、服务、主机。页面不直接查 Loki。"""

from __future__ import annotations

import logging

from log_query.logql import _escape_logql
from log_query.models import ProjectLabels
from log_query.overview import ALLOWED_WINDOWS
from log_query.timeutil import parse_time_to_ns

logger = logging.getLogger(__name__)

_LABEL_NAMES = ("environment", "service", "host")


def build_project_labels(
    port,
    project: str,
    window: str = "15m",
    *,
    start: str | None = None,
    end: str | None = None,
) -> ProjectLabels:
    """读取该项目在时间范围内出现过的环境、服务、主机。

    项目名为空，或没给起止时间且窗口不合法时抛 ValueError。
    任一标签查询失败抛 LogQueryError，调用方应整接口失败，不能把查失败记成空列表。
    start 和 end 同时传入时按这段时间查，不再套用 window。
    """
    name = (project or "").strip()
    if not name:
        raise ValueError("project is required")
    if bool(start) ^ bool(end):
        raise ValueError("start and end must be provided together")

    selector = '{project="' + _escape_logql(name) + '"}'
    if start and end:
        # 显式时间段，和日志查询用同一套 now / RFC3339 解析。
        start_ns = str(parse_time_to_ns(start))
        end_ns = str(parse_time_to_ns(end))
        shown_window = "custom"
    else:
        if window not in ALLOWED_WINDOWS:
            raise ValueError(f"window must be one of {', '.join(ALLOWED_WINDOWS)}")
        # 先取结束时间，再往前推窗口，避免两次 now 之间时钟跳动把区间倒过来。
        end_ns = str(parse_time_to_ns("now"))
        start_ns = str(parse_time_to_ns(f"now-{window}"))
        shown_window = window
    start = start_ns
    end = end_ns
    window = shown_window
    found: dict[str, list[str]] = {}
    for label in _LABEL_NAMES:
        found[label] = sorted(port.label_values(label, query=selector, start=start, end=end))
    logger.info(
        "project labels project=%s window=%s environments=%s services=%s hosts=%s",
        name,
        window,
        len(found["environment"]),
        len(found["service"]),
        len(found["host"]),
    )
    return ProjectLabels(
        project=name,
        window=window,
        environments=found["environment"],
        services=found["service"],
        hosts=found["host"],
    )
