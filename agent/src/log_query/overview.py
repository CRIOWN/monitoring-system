"""按 project 汇总 ERROR / WARN 条数。页面不直接查 Loki。"""

from __future__ import annotations

import logging

from log_query.models import ProjectCount, ProjectOverview

logger = logging.getLogger(__name__)

ALLOWED_WINDOWS = ("15m", "1h", "6h")
# 与 Grafana 规则一致：logback %-5level 打出来是 "ERROR" 和 "WARN "。
_ERROR_TOKEN = " ERROR "
_WARN_TOKEN = " WARN "


def build_project_overview(port, window: str) -> ProjectOverview:
    """列出全部 project，并统计该窗口内的 ERROR / WARN。

    标签列表或任一次计数失败时抛出 LogQueryError，调用方应整接口失败，
    不能把查失败的项目记成 0。
    """
    if window not in ALLOWED_WINDOWS:
        raise ValueError(f"window must be one of {', '.join(ALLOWED_WINDOWS)}")

    projects = set(port.label_values("project"))
    errors = _counts_by_project(port, _ERROR_TOKEN, window)
    warns = _counts_by_project(port, _WARN_TOKEN, window)
    names = {name for name in projects | set(errors) | set(warns) if name.strip()}
    items = [
        ProjectCount(
            project=name,
            error_count=errors.get(name, 0),
            warn_count=warns.get(name, 0),
        )
        for name in names
    ]
    items.sort(key=lambda item: (-item.error_count, -item.warn_count, item.project))
    logger.info("project overview window=%s projects=%s", window, len(items))
    return ProjectOverview(window=window, items=items)


def _counts_by_project(port, token: str, window: str) -> dict[str, int]:
    # token 和 window 都来自本模块常量，不接受外部拼接。
    logql = f'sum by (project) (count_over_time({{project=~".+"}} |= "{token}" [{window}]))'
    counts: dict[str, int] = {}
    for row in port.instant_query(logql):
        project = str((row.get("metric") or {}).get("project") or "").strip()
        if not project:
            continue
        counts[project] = int(row.get("value") or 0)
    return counts
