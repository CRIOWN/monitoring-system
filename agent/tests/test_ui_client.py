"""AgentClient 只检查 URL 和错误文案，不启动页面。"""

import json

import httpx

from log_agent.ui.client import AgentClient, AgentError


def test_overview_sends_window_and_http_detail_is_shown():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/projects/overview":
            assert request.url.params["window"] == "1h"
            return httpx.Response(200, json={"window": "1h", "items": []})
        return httpx.Response(400, json={"detail": "at least one stream selector is required"})

    client = AgentClient("http://agent/", transport=httpx.MockTransport(handler))
    assert client.overview("1h")["window"] == "1h"
    try:
        client.query_logs({"limit": 1})
    except AgentError as exc:
        assert "stream selector" in str(exc)
    else:
        raise AssertionError("expected AgentError")


def test_labels_sends_project_window_and_maps_502():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/projects/labels"
        assert request.url.params["project"] == "example-app"
        assert request.url.params["window"] == "1h"
        return httpx.Response(502, json={"detail": "loki label values failed"})

    client = AgentClient("http://agent/", transport=httpx.MockTransport(handler))
    try:
        client.labels("example-app", "1h")
    except AgentError as exc:
        assert "loki label values failed" in str(exc)
    else:
        raise AssertionError("expected AgentError")


def test_save_llm_settings_puts_body_and_maps_detail():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "PUT"
        assert request.url.path == "/api/settings/llm"
        assert json.loads(request.content)["model"] == "demo"
        return httpx.Response(400, json={"detail": "model is required"})

    client = AgentClient("http://agent/", transport=httpx.MockTransport(handler))
    try:
        client.save_llm_settings({"model": "demo"})
    except AgentError as exc:
        assert "model is required" in str(exc)
    else:
        raise AssertionError("expected AgentError")


def test_connection_error_names_the_base_url():
    def handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    client = AgentClient("http://127.0.0.1:8088", transport=httpx.MockTransport(handler))
    try:
        client.health()
    except AgentError as exc:
        assert "无法连接 agent" in str(exc)
        assert "127.0.0.1:8088" in str(exc)
    else:
        raise AssertionError("expected AgentError")
