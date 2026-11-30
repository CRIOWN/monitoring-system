"""Loki ???? LogQueryRequest ??? LogQL ????? query_range?"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urljoin

import httpx

from log_query.logql import compile_logql
from log_query.models import LogLine, LogQueryError, LogQueryRequest, LogQueryResult
from log_query.timeutil import parse_time_to_ns

logger = logging.getLogger(__name__)

# base-system 的 trace 在 [service,traceId,spanId]。Example 的 logback 是另一套格式。
_TRACE_IN_MESSAGE = re.compile(r"\[([^,\]]+),([^,\]]+),([^,\]]+)\]")
# %d [%thread] [%X{traceId}] %-5level %logger - %msg
_LOGBACK_LINE = re.compile(
    r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3} \[([^\]]*)\] \[([^\]]*)\] (\S+)\s+(\S+) - (.*)$",
    re.DOTALL,
)
_LEVEL_WORD = re.compile(r"\b(ERROR|WARN|INFO|DEBUG|TRACE)\b")
_LEVEL_FIELD = re.compile(r"(?i)\blevel=(debug|info|warn|warning|error|trace)\b")


class LokiLogQueryAdapter:
    """??????? Loki ?????? HTTP ??? query()??? Loki URL?"""

    def __init__(
        self,
        base_url: str,
        *,
        http_client: httpx.Client | None = None,
        timeout_seconds: float = 30.0,
    ):
        self._base_url = base_url.rstrip("/")
        self._owns_client = http_client is None
        self._http = http_client or httpx.Client(timeout=timeout_seconds)

    def query(self, request: LogQueryRequest) -> LogQueryResult:
        logql = compile_logql(request)
        start_ns = parse_time_to_ns(request.start)
        end_ns = parse_time_to_ns(request.end)
        if start_ns >= end_ns:
            raise LogQueryError("start must be earlier than end")
        url = urljoin(self._base_url + "/", "loki/api/v1/query_range")
        params = {
            "query": logql,
            "start": str(start_ns),
            "end": str(end_ns),
            "limit": str(request.limit),
            "direction": "backward",
        }
        try:
            response = self._http.get(url, params=params)
            response.raise_for_status()
            payload = response.json()
        except httpx.HTTPStatusError as exc:
            logger.warning("loki query http error status=%s: %s", exc.response.status_code, exc)
            raise LogQueryError(f"loki query failed: HTTP {exc.response.status_code}") from exc
        except httpx.HTTPError as exc:
            logger.warning("loki query network error: %s", exc)
            raise LogQueryError(f"loki query failed: {exc}") from exc
        except ValueError as exc:
            logger.warning("loki query returned invalid json: %s", exc)
            raise LogQueryError("loki query failed: invalid json") from exc

        lines = _parse_loki_result(payload)
        truncated = len(lines) >= request.limit
        if truncated:
            lines = lines[: request.limit]
        logger.info("loki query ok logql=%s lines=%s truncated=%s", logql, len(lines), truncated)
        return LogQueryResult(lines=lines, truncated=truncated)

    def label_values(
        self,
        name: str,
        *,
        query: str | None = None,
        start: str | None = None,
        end: str | None = None,
    ) -> list[str]:
        """读取某个 Loki 标签的取值。name 只允许普通标签名。

        query、start、end 可选。传入后只返回该选择器和时间范围内出现过的值。
        """
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name or ""):
            raise LogQueryError(f"invalid label name: {name}")
        url = urljoin(self._base_url + "/", f"loki/api/v1/label/{name}/values")
        params = {}
        if query:
            params["query"] = query
        if start:
            params["start"] = start
        if end:
            params["end"] = end
        payload = self._get_json(url, params=params or None, action="loki label values")
        data = payload.get("data") or []
        if not isinstance(data, list):
            raise LogQueryError("loki label values failed: invalid payload")
        return [str(item) for item in data if str(item).strip()]

    def instant_query(self, logql: str) -> list[dict]:
        """执行即时指标查询。返回 metric 标签和数值，供按项目计数。"""
        url = urljoin(self._base_url + "/", "loki/api/v1/query")
        payload = self._get_json(url, params={"query": logql}, action="loki instant query")
        data = payload.get("data") or {}
        result_type = data.get("resultType")
        if result_type not in (None, "vector"):
            raise LogQueryError(f"loki instant query failed: unexpected resultType {result_type}")
        rows: list[dict] = []
        for item in data.get("result") or []:
            metric = item.get("metric") or {}
            value = item.get("value") or [None, "0"]
            try:
                number = float(value[1])
            except (TypeError, ValueError, IndexError) as exc:
                raise LogQueryError("loki instant query failed: invalid value") from exc
            rows.append({"metric": {str(k): str(v) for k, v in metric.items()}, "value": number})
        return rows

    def _get_json(self, url: str, params: Optional[dict], *, action: str) -> dict:
        try:
            response = self._http.get(url, params=params)
            response.raise_for_status()
            payload = response.json()
        except httpx.HTTPStatusError as exc:
            logger.warning("%s http error status=%s: %s", action, exc.response.status_code, exc)
            raise LogQueryError(f"{action} failed: HTTP {exc.response.status_code}") from exc
        except httpx.HTTPError as exc:
            logger.warning("%s network error: %s", action, exc)
            raise LogQueryError(f"{action} failed: {exc}") from exc
        except ValueError as exc:
            logger.warning("%s invalid json: %s", action, exc)
            raise LogQueryError(f"{action} failed: invalid json") from exc
        if not isinstance(payload, dict):
            raise LogQueryError(f"{action} failed: invalid payload")
        return payload

    def close(self) -> None:
        if self._owns_client:
            self._http.close()


def _parse_loki_result(payload: dict) -> list[LogLine]:
    data = payload.get("data") or {}
    streams = data.get("result") or []
    lines: list[LogLine] = []
    for stream in streams:
        labels = {str(k): str(v) for k, v in (stream.get("stream") or {}).items()}
        for pair in stream.get("values") or []:
            if not isinstance(pair, (list, tuple)) or len(pair) < 2:
                continue
            ts_raw, message = str(pair[0]), str(pair[1])
            classified = _classify_message(message)
            trace_id = _trace_id_from_message(message) or classified["trace_id"]
            # 行内后半段可能引用别的查询条件，等级以 logback / level= / 标签为准。
            level = classified["level"] or _normalize_level(labels.get("detected_level") or labels.get("level"))
            lines.append(
                LogLine(
                    timestamp=_ns_to_iso(ts_raw),
                    service=labels.get("service"),
                    host=labels.get("host"),
                    environment=labels.get("environment"),
                    message=message,
                    trace_id=trace_id,
                    level=level,
                    thread=classified["thread"],
                    logger=classified["logger"],
                    labels=labels,
                )
            )
    return lines


def _classify_message(message: str) -> dict:
    """从一行日志里拆等级、线程、logger。对不上 logback 时只尽量认出等级。"""
    matched = _LOGBACK_LINE.match(message or "")
    if matched:
        thread, trace_id, level, logger_name, _msg = matched.groups()
        return {
            "thread": thread.strip() or None,
            "trace_id": trace_id.strip() or None,
            "level": level.strip() or None,
            "logger": logger_name.strip() or None,
        }
    field = _LEVEL_FIELD.search(message or "")
    if field:
        return {
            "thread": None,
            "trace_id": None,
            "level": _normalize_level(field.group(1)),
            "logger": None,
        }
    # 只看开头，避免正文里引用的 " ERROR " 把 info 行标成 ERROR。
    level_match = _LEVEL_WORD.search((message or "")[:160])
    return {
        "thread": None,
        "trace_id": None,
        "level": level_match.group(1) if level_match else None,
        "logger": None,
    }


def _normalize_level(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    text = value.strip().upper()
    if text == "WARNING":
        return "WARN"
    if text in {"ERROR", "WARN", "INFO", "DEBUG", "TRACE"}:
        return text
    return None


def _trace_id_from_message(message: str) -> Optional[str]:
    match = _TRACE_IN_MESSAGE.search(message)
    if not match:
        return None
    return match.group(2).strip() or None


def _ns_to_iso(ts_raw: str) -> str:
    try:
        nanos = int(ts_raw)
        seconds = nanos / 1_000_000_000
        return datetime.fromtimestamp(seconds, tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError):
        return ts_raw
