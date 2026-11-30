"""Grafana 接入持久化、连通性和 Loki 热切换。"""
import httpx
import pytest
from fastapi.testclient import TestClient

from log_agent.api.app import create_app
from log_agent.grafana_settings import GrafanaUpdate, normalize_url, probe_connections
from log_agent.runtime_settings import RuntimeSettingsStore
from log_query import LogQueryResult


def test_settings_defaults_and_database_override_survive_reopen(monkeypatch):
    monkeypatch.setenv("GRAFANA_ROOT_URL", "https://monitor.example/grafana/")
    monkeypatch.setenv("LOKI_URL", "http://loki-old:3100/")
    monkeypatch.delenv("GRAFANA_URL", raising=False)
    client = TestClient(create_app())
    original_mail = client.get("/api/settings/mail").json()
    original_code = client.get("/api/settings/code-lookup").json()
    initial = client.get("/api/settings/grafana")
    assert initial.status_code == 200
    assert initial.json()["grafana_url"] == "https://monitor.example/grafana"
    assert initial.json()["loki_url"] == "http://loki-old:3100"
    response = client.put("/api/settings/grafana", json={
        "grafana_url": " http://localhost:3000/ ", "loki_url": "https://logs.example/central/",
    })
    assert response.status_code == 200
    assert response.json() == {"grafana_url": "http://localhost:3000", "loki_url": "https://logs.example/central", "source": "database"}
    reopened = TestClient(create_app()).get("/api/settings/grafana")
    assert reopened.json() == response.json()
    assert client.get("/api/settings/mail").json() == original_mail
    assert client.get("/api/settings/code-lookup").json() == original_code


@pytest.mark.parametrize("url", ["file:///etc/passwd", "javascript:alert(1)", "http://u:p@host:3000", "http://host?token=secret", "https://host/#token", "http://host:99999", "http://", "http://host/with space", "http://host/\x00", "http://[v1.host]"])
def test_bad_addresses_are_rejected_without_overwriting(url):
    client = TestClient(create_app())
    old = client.get("/api/settings/grafana").json()
    response = client.put("/api/settings/grafana", json={"grafana_url": url, "loki_url": "http://localhost:3100"})
    assert response.status_code == 400
    assert client.get("/api/settings/grafana").json() == old


def test_probe_uses_subpaths_and_keeps_results_independent():
    seen = []
    def handler(request):
        seen.append(str(request.url))
        if request.url.path.endswith("api/health"):
            return httpx.Response(200, json={"database": "ok", "version": "13.1.0"})
        return httpx.Response(503, text="not ready")
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        result = probe_connections(GrafanaUpdate(grafana_url="https://host/grafana", loki_url="https://host/logs"), http_client=http)
    assert result["grafana"]["ok"] is True
    assert result["loki"]["ok"] is False
    assert seen == ["https://host/grafana/api/health", "https://host/logs/ready"]


def test_probe_requires_real_health_payload_and_reports_timeout():
    def handler(request):
        if request.url.host == "grafana":
            return httpx.Response(200, text="<html>login</html>")
        raise httpx.ConnectTimeout("unreachable", request=request)
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        result = probe_connections(GrafanaUpdate(grafana_url="http://grafana", loki_url="http://loki"), http_client=http)
    assert result["grafana"]["ok"] is False
    assert result["loki"]["ok"] is False
    assert "超时" in result["loki"]["message"]


def test_probe_does_not_follow_redirects_or_modify_saved_settings(monkeypatch):
    old = RuntimeSettingsStore().grafana_view()
    seen = []
    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(302, headers={"Location": "http://elsewhere/"})
    with httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True) as http:
        result = probe_connections(GrafanaUpdate(grafana_url="http://grafana", loki_url="http://loki"), http_client=http)
    assert len(seen) == 2
    assert not result["grafana"]["ok"] and not result["loki"]["ok"]
    assert RuntimeSettingsStore().grafana_view() == old


def test_saved_loki_address_is_used_by_next_query(monkeypatch):
    seen = []
    class Adapter:
        def __init__(self, url):
            seen.append(url)
        def query(self, query):
            return LogQueryResult(lines=[], truncated=False)
    monkeypatch.setenv("LOKI_URL", "http://old:3100")
    monkeypatch.setattr("log_agent.api.app.LokiLogQueryAdapter", Adapter)
    app = create_app()
    client = TestClient(app)
    assert client.post("/api/logs/query", json={"project": "A"}).status_code == 200
    app.state.alert_service = object()
    assert client.put("/api/settings/grafana", json={"grafana_url": "http://localhost:3000", "loki_url": "http://new:3100"}).status_code == 200
    assert app.state.alert_service is None
    assert client.post("/api/logs/query", json={"project": "A"}).status_code == 200
    assert seen == ["http://old:3100", "http://new:3100"]


def test_preview_connection_endpoint_does_not_save(monkeypatch):
    def handler(request):
        if request.url.path.endswith("api/health"):
            return httpx.Response(200, json={"database": "ok"})
        return httpx.Response(200, text="ready")
    client = TestClient(create_app())
    original = client.get("/api/settings/grafana").json()
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        monkeypatch.setattr("log_agent.api.app.probe_connections", lambda body: probe_connections(body, http_client=http))
        response = client.post("/api/settings/grafana/test", json={"grafana_url": "http://preview:3000", "loki_url": "http://preview:3100"})
    assert response.status_code == 200
    assert response.json()["grafana"]["ok"] is True
    assert response.json()["loki"]["ok"] is True
    assert client.get("/api/settings/grafana").json() == original


@pytest.mark.parametrize("endpoint,payload", [
    ("/api/logs/query", {"project": "A"}),
    ("/api/alerts/grafana", {"alerts": []}),
])
def test_save_cannot_be_undone_by_inflight_old_client_initialization(monkeypatch, endpoint, payload):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    entered, release, save_requested, save_finished = (Event() for _ in range(4))
    seen = []
    class Store:
        view = {"grafana_url": "http://grafana:3000", "loki_url": "http://old:3100", "source": "database"}
        def grafana_view(self):
            return dict(self.view)
        def save_grafana(self, grafana_url, loki_url):
            self.view = {"grafana_url": grafana_url, "loki_url": loki_url, "source": "database"}
            return self.grafana_view()
    class Adapter:
        def __init__(self, url):
            self.url = url
            seen.append(url)
            if url == "http://old:3100":
                entered.set()
                assert release.wait(5)
        def query(self, query):
            return LogQueryResult(lines=[], truncated=False)

    store = Store()
    monkeypatch.setattr("log_agent.api.app._settings_store", lambda: store)
    monkeypatch.setattr("log_agent.api.app.LokiLogQueryAdapter", Adapter)
    client = TestClient(create_app(llm_client=object()))
    def save():
        save_requested.set()
        try:
            return client.put("/api/settings/grafana", json={"grafana_url": "http://grafana:3000", "loki_url": "http://new:3100"})
        finally:
            save_finished.set()
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(client.post, endpoint, json=payload)
        try:
            assert entered.wait(3)
            updating = pool.submit(save)
            assert save_requested.wait(3)
            # 无锁实现会在旧构造器返回前保存成功；有锁实现应先完成初始化。
            save_finished.wait(0.3)
        finally:
            release.set()
        assert first.result(timeout=5).status_code == 200
        assert updating.result(timeout=5).status_code == 200
    assert client.post(endpoint, json=payload).status_code == 200
    assert seen == ["http://old:3100", "http://new:3100"]
