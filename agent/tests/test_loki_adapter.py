"""Loki adapter??? query_range?????? LogLine?"""

import httpx
import pytest

from log_query import LogQueryError, LogQueryRequest
from log_query.loki import LokiLogQueryAdapter


def _loki_payload(line: str, ts_ns: str = "1700000000000000000", labels=None):
    return {
        "status": "success",
        "data": {
            "resultType": "streams",
            "result": [
                {
                    "stream": labels or {
                        "service": "gateway-service",
                        "environment": "prod",
                        "host": "host-1",
                    },
                    "values": [[ts_ns, line]],
                }
            ],
        },
    }


def test_adapter_maps_streams_and_parses_trace_id():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["params"] = dict(request.url.params)
        return httpx.Response(200, json=_loki_payload("[gateway,abcd1234,span9] boom"))

    client = httpx.Client(transport=httpx.MockTransport(handler), base_url="http://loki")
    adapter = LokiLogQueryAdapter("http://loki", http_client=client)
    result = adapter.query(LogQueryRequest(service="gateway-service", limit=50))
    assert result.truncated is False
    assert len(result.lines) == 1
    line = result.lines[0]
    assert line.message == "[gateway,abcd1234,span9] boom"
    assert line.trace_id == "abcd1234"
    assert line.service == "gateway-service"
    assert line.environment == "prod"
    assert captured["params"]["query"] == '{service="gateway-service"}'
    assert captured["params"]["limit"] == "50"
    assert captured["params"]["direction"] == "backward"
    assert "/loki/api/v1/query_range" in captured["url"]


def test_adapter_marks_truncated_when_hit_limit():
    def handler(_request: httpx.Request) -> httpx.Response:
        payload = _loki_payload("a")
        payload["data"]["result"][0]["values"] = [
            ["1700000000000000001", "one"],
            ["1700000000000000002", "two"],
        ]
        return httpx.Response(200, json=payload)

    client = httpx.Client(transport=httpx.MockTransport(handler), base_url="http://loki")
    adapter = LokiLogQueryAdapter("http://loki", http_client=client)
    result = adapter.query(LogQueryRequest(service="gateway-service", limit=2))
    assert result.truncated is True
    assert len(result.lines) == 2


def test_adapter_splits_logback_level_thread_and_logger():
    line = "2026-10-25 10:00:00.123 [http-nio-1] [trace-9] ERROR com.example.Foo - boom"
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_loki_payload(line))

    client = httpx.Client(transport=httpx.MockTransport(handler), base_url="http://loki")
    adapter = LokiLogQueryAdapter("http://loki", http_client=client)
    parsed = adapter.query(LogQueryRequest(service="example-service")).lines[0]
    assert parsed.level == "ERROR"
    assert parsed.thread == "http-nio-1"
    assert parsed.logger == "com.example.Foo"
    assert parsed.trace_id == "trace-9"
    assert parsed.message == line


def test_level_field_wins_over_error_text_later_in_the_line():
    line = 'level=info ts=now query="|= \\" ERROR \\""'

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_loki_payload(line, labels={"detected_level": "info", "service": "loki"}))

    client = httpx.Client(transport=httpx.MockTransport(handler), base_url="http://loki")
    adapter = LokiLogQueryAdapter("http://loki", http_client=client)
    parsed = adapter.query(LogQueryRequest(service="loki")).lines[0]
    assert parsed.level == "INFO"


def test_adapter_reads_label_values_and_instant_vector():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/label/project/values"):
            return httpx.Response(200, json={"data": ["example-app", ""]})
        return httpx.Response(
            200,
            json={
                "data": {
                    "resultType": "vector",
                    "result": [{"metric": {"project": "example-app"}, "value": [1, "3"]}],
                }
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler), base_url="http://loki")
    adapter = LokiLogQueryAdapter("http://loki", http_client=client)
    assert adapter.label_values("project") == ["example-app"]
    rows = adapter.instant_query('sum by (project) (count_over_time({project=~".+"}[15m]))')
    assert rows == [{"metric": {"project": "example-app"}, "value": 3.0}]


def test_adapter_label_values_forwards_selector_and_time():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["params"] = dict(request.url.params)
        return httpx.Response(200, json={"data": ["prod", ""]})

    client = httpx.Client(transport=httpx.MockTransport(handler), base_url="http://loki")
    adapter = LokiLogQueryAdapter("http://loki", http_client=client)
    values = adapter.label_values(
        "environment",
        query='{project="Beam\\"s"}',
        start="100",
        end="200",
    )
    assert values == ["prod"]
    assert captured["path"].endswith("/label/environment/values")
    assert captured["params"]["query"] == '{project="Beam\\"s"}'
    assert captured["params"]["start"] == "100"
    assert captured["params"]["end"] == "200"


def test_adapter_rejects_bad_label_name():
    adapter = LokiLogQueryAdapter("http://loki", http_client=httpx.Client(transport=httpx.MockTransport(lambda _r: httpx.Response(200))))
    with pytest.raises(LogQueryError):
        adapter.label_values("project name")


def test_adapter_wraps_loki_http_error():
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="loki down")

    client = httpx.Client(transport=httpx.MockTransport(handler), base_url="http://loki")
    adapter = LokiLogQueryAdapter("http://loki", http_client=client)
    with pytest.raises(LogQueryError):
        adapter.query(LogQueryRequest(service="gateway-service"))
