"""Grafana webhook HTTP：入站告警、按 fingerprint 查询。"""

import json

import pytest
from fastapi.testclient import TestClient

from log_agent.alerts import AlertSettings
from log_agent.api.app import create_app
from llm_client import ChatResult
from log_query import LogLine, LogQueryResult


@pytest.fixture(autouse=True)
def _isolate_alert_db(tmp_path, monkeypatch):
    """告警接口默认写仓库 data 目录。测试必须换到临时库，避免把样例写进真实历史。"""
    monkeypatch.setenv("ALERT_DB_PATH", str(tmp_path / "alerts.sqlite"))


class FakeLlm:
    def __init__(self, content=None):
        self.content = content or json.dumps(
            {
                "summary": "NPE",
                "suspected_cause": "null",
                "evidence": ["ERROR"],
                "recommendations": ["check"],
                "confidence": "medium",
            }
        )
        self.calls = []

    def chat(self, messages, *, json_mode=False):
        self.calls.append({"messages": messages, "json_mode": json_mode})
        return ChatResult(content=self.content, model="demo", input_tokens=1, output_tokens=1)


class FakeLogQueryPort:
    def __init__(self):
        self.seen = []

    def query(self, request):
        self.seen.append(request)
        return LogQueryResult(
            lines=[LogLine(timestamp="t", message="ERROR boom", service=request.service)],
            truncated=False,
        )


class BoomNotifier:
    def notify(self, event):
        raise RuntimeError("notify exploded")


def _firing_body(**alert_overrides):
    alert = {
        "status": "firing",
        "labels": {"alertname": "TooManyErrors", "service": "gateway", "environment": "prod"},
        "annotations": {"summary": "too many errors"},
        "startsAt": "2026-09-01T07:00:00Z",
        "fingerprint": "fp-http-1",
    }
    alert.update(alert_overrides)
    return {"status": "firing", "alerts": [alert]}


def test_grafana_webhook_firing_returns_report():
    port = FakeLogQueryPort()
    llm = FakeLlm()
    app = create_app(log_query_port=port, llm_client=llm)
    response = TestClient(app).post("/api/alerts/grafana", json=_firing_body())
    assert response.status_code == 200
    body = response.json()
    assert body["results"][0]["fingerprint"] == "fp-http-1"
    assert body["results"][0]["skipped"] is None
    assert body["results"][0]["report"]["summary"] == "NPE"
    assert port.seen[0].service == "gateway"
    assert llm.calls


def test_grafana_resolved_does_not_query_loki():
    port = FakeLogQueryPort()
    app = create_app(log_query_port=port, llm_client=FakeLlm())
    response = TestClient(app).post(
        "/api/alerts/grafana",
        json={
            "status": "resolved",
            "alerts": [
                {
                    "status": "resolved",
                    "labels": {"alertname": "TooManyErrors", "service": "gateway"},
                    "fingerprint": "fp-http-1",
                    "startsAt": "2026-09-01T07:00:00Z",
                }
            ],
        },
    )
    assert response.status_code == 200
    assert response.json()["results"] == []
    assert port.seen == []


def test_get_alert_by_fingerprint():
    app = create_app(log_query_port=FakeLogQueryPort(), llm_client=FakeLlm())
    client = TestClient(app)
    client.post("/api/alerts/grafana", json=_firing_body())
    response = client.get("/api/alerts/fp-http-1")
    assert response.status_code == 200
    assert response.json()["report"]["summary"] == "NPE"


def test_list_alerts_is_newest_first_and_can_filter_project():
    app = create_app(log_query_port=FakeLogQueryPort(), llm_client=FakeLlm())
    client = TestClient(app)
    client.post("/api/alerts/grafana", json=_firing_body(fingerprint="fp-old", labels={"service": "a", "project": "old"}))
    client.post(
        "/api/alerts/grafana",
        json=_firing_body(fingerprint="fp-new", labels={"alertname": "Example", "service": "example", "project": "example-app"}),
    )
    listed = client.get("/api/alerts")
    assert listed.status_code == 200
    items = listed.json()["items"]
    assert [item["fingerprint"] for item in items[:2]] == ["fp-new", "fp-old"]
    filtered = client.get("/api/alerts", params={"project": "example-app"})
    assert [item["fingerprint"] for item in filtered.json()["items"]] == ["fp-new"]
    assert client.get("/api/alerts/fp-new").status_code == 200


def test_overview_rejects_unknown_window_and_returns_counts():
    class OverviewPort(FakeLogQueryPort):
        def label_values(self, name):
            assert name == "project"
            return ["example-app", "quiet"]

        def instant_query(self, logql):
            if " ERROR " in logql:
                return [{"metric": {"project": "example-app"}, "value": 1}]
            return []

    app = create_app(log_query_port=OverviewPort(), llm_client=FakeLlm())
    client = TestClient(app)
    bad = client.get("/api/projects/overview", params={"window": "7d"})
    assert bad.status_code == 400
    ok = client.get("/api/projects/overview", params={"window": "6h"})
    assert ok.status_code == 200
    body = ok.json()
    assert body["window"] == "6h"
    assert body["items"][0]["project"] == "example-app"
    assert body["items"][0]["error_count"] == 1
    assert body["items"][1] == {"project": "quiet", "error_count": 0, "warn_count": 0}


def test_overview_loki_failure_is_502():
    class BrokenPort(FakeLogQueryPort):
        def label_values(self, name):
            from log_query import LogQueryError

            raise LogQueryError("loki down")

    app = create_app(log_query_port=BrokenPort(), llm_client=FakeLlm())
    response = TestClient(app).get("/api/projects/overview")
    assert response.status_code == 502
    assert "loki down" in response.json()["detail"]


def test_get_unknown_fingerprint_is_404():
    app = create_app(log_query_port=FakeLogQueryPort(), llm_client=FakeLlm())
    response = TestClient(app).get("/api/alerts/no-such")
    assert response.status_code == 404


def test_webhook_token_rejected_when_configured():
    app = create_app(
        log_query_port=FakeLogQueryPort(),
        llm_client=FakeLlm(),
        alert_settings=AlertSettings(webhook_token="secret"),
    )
    client = TestClient(app)
    denied = client.post("/api/alerts/grafana", json=_firing_body())
    assert denied.status_code == 401
    ok = client.post(
        "/api/alerts/grafana",
        json=_firing_body(),
        headers={"X-Webhook-Token": "secret"},
    )
    assert ok.status_code == 200


def test_notify_failure_still_returns_200():
    app = create_app(
        log_query_port=FakeLogQueryPort(),
        llm_client=FakeLlm(),
        notifier=BoomNotifier(),
    )
    response = TestClient(app).post("/api/alerts/grafana", json=_firing_body())
    assert response.status_code == 200
    assert response.json()["results"][0]["report"]["summary"] == "NPE"
