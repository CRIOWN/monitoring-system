"""HTTP ???????"""

from fastapi.testclient import TestClient

from log_agent.api.app import create_app
from log_query import LogLine, LogQueryError, LogQueryResult


class FakeLogQueryPort:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.seen = []

    def query(self, request):
        self.seen.append(request)
        if self.error is not None:
            raise self.error
        return self.result


def test_health_does_not_probe_loki():
    app = create_app(log_query_port=FakeLogQueryPort())
    response = TestClient(app).get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_query_returns_lines():
    port = FakeLogQueryPort(
        result=LogQueryResult(
            lines=[
                LogLine(
                    timestamp="2024-01-01T00:00:00+00:00",
                    service="gateway-service",
                    message="boom",
                    labels={"service": "gateway-service"},
                )
            ],
            truncated=False,
        )
    )
    app = create_app(log_query_port=port)
    response = TestClient(app).post("/api/logs/query", json={"service": "gateway-service"})
    assert response.status_code == 200
    body = response.json()
    assert body["truncated"] is False
    assert body["lines"][0]["message"] == "boom"
    assert port.seen[0].service == "gateway-service"


def test_query_rejects_empty_stream_selector():
    app = create_app(log_query_port=FakeLogQueryPort())
    response = TestClient(app).post("/api/logs/query", json={"text_contains": "ERROR"})
    assert response.status_code == 400
    assert "selector" in response.json()["detail"].lower()


def test_query_rejects_unknown_severity():
    app = create_app(log_query_port=FakeLogQueryPort())
    response = TestClient(app).post(
        "/api/logs/query",
        json={"project": "example-app", "severity": "fatal"},
    )
    assert response.status_code == 400
    assert "severity" in response.json()["detail"].lower()


def test_query_loki_failure_is_502():
    port = FakeLogQueryPort(error=LogQueryError("loki query failed: HTTP 500"))
    app = create_app(log_query_port=port)
    response = TestClient(app).post("/api/logs/query", json={"service": "gateway"})
    assert response.status_code == 502
    assert "loki" in response.json()["detail"].lower()
