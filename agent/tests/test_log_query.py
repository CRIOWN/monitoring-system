"""LogQL ????????????? -> Loki ??????????"""

import pytest

from log_query import LogQueryError, LogQueryRequest, compile_logql, parse_time_to_ns


def test_compile_logql_joins_labels_and_line_filters():
    request = LogQueryRequest(
        environment="prod",
        service="gateway-service",
        text_contains="ERROR",
        trace_id="abc123",
    )
    query = compile_logql(request)
    assert query == (
        '{environment="prod", service="gateway-service"} '
        '|= "abc123" |= "ERROR"'
    )


def test_compile_logql_puts_severity_before_keyword():
    request = LogQueryRequest(project="example-app", severity="error", text_contains="timeout")
    assert compile_logql(request) == '{project="example-app"} |= " ERROR " |= "timeout"'


def test_compile_logql_omits_severity_token_when_absent():
    request = LogQueryRequest(project="example-app", text_contains="timeout")
    query = compile_logql(request)
    assert '|= " ERROR "' not in query
    assert '|= " WARN "' not in query
    assert '|= "timeout"' in query


def test_compile_logql_rejects_empty_stream_selector():
    request = LogQueryRequest(text_contains="ERROR")
    with pytest.raises(LogQueryError) as exc:
        compile_logql(request)
    assert "stream selector" in str(exc.value).lower() or "selector" in str(exc.value).lower()


def test_compile_logql_escapes_quotes_in_filters():
    request = LogQueryRequest(service="svc", text_contains='foo"bar\\baz')
    query = compile_logql(request)
    assert r'|= "foo\"bar\\baz"' in query


def test_parse_now_and_relative_minutes(monkeypatch):
    # ?????????????????
    monkeypatch.setattr(
        "log_query.timeutil.time.time",
        lambda: 1_700_000_000.0,
    )
    now_ns = parse_time_to_ns("now")
    past_ns = parse_time_to_ns("now-15m")
    assert now_ns == 1_700_000_000 * 1_000_000_000
    assert now_ns - past_ns == 15 * 60 * 1_000_000_000


def test_parse_rfc3339():
    ns = parse_time_to_ns("2024-01-02T03:04:05Z")
    # 2024-01-02 03:04:05 UTC
    assert ns == 1_704_164_645 * 1_000_000_000
