"""选中日志的项目标签用于归属，不应强制查询更多日志。"""
import json
from types import SimpleNamespace

from fastapi.testclient import TestClient
from log_agent.api.app import create_app
from log_query import LogQueryError


class OfflineLoki:
    def query(self, request):
        raise LogQueryError("Loki is offline")


class Model:
    def __init__(self):
        self.messages = []

    def chat(self, messages, **kwargs):
        self.messages = messages
        return SimpleNamespace(content=json.dumps({
            "summary": "selected evidence", "suspected_cause": "timeout",
            "evidence": ["selected stack"], "recommendations": ["check"],
            "confidence": "medium",
        }))


class CodeLookup:
    def __init__(self):
        self.service = None

    def lookup(self, logs, service):
        self.service = service
        return "source fragment"


def test_pasted_evidence_does_not_query_loki_when_project_is_metadata(monkeypatch):
    monkeypatch.setattr("log_agent.api.app.maybe_send_analysis_mail", lambda **kwargs: None)
    model = Model()
    lookup = CodeLookup()
    client = TestClient(create_app(log_query_port=OfflineLoki(), llm_client=model, code_lookup=lookup))
    response = client.post("/api/logs/analyze", json={
        "project": "A", "service": "gateway", "log_text": "selected stack",
        "query_loki": False,
    })
    assert response.status_code == 200
    assert response.json()["queried_line_count"] == 0
    assert "selected stack" in model.messages[-1].content
    assert lookup.service == "gateway"
    assert "source fragment" in model.messages[-1].content


def test_query_disabled_requires_pasted_evidence():
    client = TestClient(create_app(log_query_port=OfflineLoki(), llm_client=Model()))
    response = client.post("/api/logs/analyze", json={"project": "A", "query_loki": False})
    assert response.status_code == 400
