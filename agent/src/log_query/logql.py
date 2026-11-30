"""把结构化查询编译成 LogQL。HTTP / 分析层不要自己拼表达式。"""

from __future__ import annotations

from log_query.models import LogQueryError, LogQueryRequest

_LABEL_ORDER = ("environment", "service", "host", "project", "container")
# logback %-5level 打出来带空格，和总览、Grafana 规则用同一段文字。
_SEVERITY_TOKENS = {"error": " ERROR ", "warn": " WARN "}


def compile_logql(request: LogQueryRequest) -> str:
    if not request.has_stream_selector():
        raise LogQueryError("at least one stream selector is required (environment/service/host/project/container)")

    matchers = []
    for name in _LABEL_ORDER:
        value = getattr(request, name)
        if value and str(value).strip():
            matchers.append(f'{name}="{_escape_logql(str(value).strip())}"')
    query = "{" + ", ".join(matchers) + "}"

    # 级别放在关键字前面，这样「ERROR 里再搜 timeout」是两次正文过滤。
    line_filters: list[str] = []
    if request.severity:
        token = _SEVERITY_TOKENS.get(request.severity)
        if token is None:
            raise LogQueryError("severity must be error or warn")
        line_filters.append(token)
    for filter_value in (request.trace_id, request.text_contains):
        if filter_value and filter_value.strip():
            line_filters.append(filter_value.strip())
    for filter_value in line_filters:
        query += f' |= "{_escape_logql(filter_value)}"'
    return query


def _escape_logql(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')
