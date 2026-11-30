"""模型配置：文件优先，接口不回显密钥。"""

import json

import pytest
from fastapi.testclient import TestClient

from log_agent.api.app import create_app
from log_agent.llm_settings import (
    LlmSettingsError,
    LlmSettingsUpdate,
    public_view,
    resolve_config,
    save_settings,
)
from log_query import LogQueryResult


class _Port:
    def query(self, request):
        return LogQueryResult(lines=[], truncated=False)


def _isolate(monkeypatch, tmp_path):
    monkeypatch.setenv("LLM_SETTINGS_PATH", str(tmp_path / "llm.json"))
    monkeypatch.setenv("LLM_BASE_URL", "https://env.example/v1")
    monkeypatch.setenv("LLM_API_KEY", "env-key")
    monkeypatch.setenv("LLM_MODEL", "env-model")
    monkeypatch.delenv("LLM_TIMEOUT_SECONDS", raising=False)


def test_file_overrides_env_and_hides_key(tmp_path, monkeypatch):
    _isolate(monkeypatch, tmp_path)
    view = save_settings(
        LlmSettingsUpdate(
            base_url="https://file.example/v1",
            model="file-model",
            timeout_seconds=30,
            api_key="test-file-placeholder",
        )
    )
    config = resolve_config()
    assert config.base_url == "https://file.example/v1"
    assert config.model == "file-model"
    assert config.api_key == "test-file-placeholder"
    assert config.timeout_seconds == 30
    assert view["source"] == "file"
    assert view["api_key_set"] is True
    assert "api_key" not in view


def test_blank_key_keeps_the_saved_one(tmp_path, monkeypatch):
    _isolate(monkeypatch, tmp_path)
    save_settings(
        LlmSettingsUpdate(base_url="https://file.example/v1", model="file-model", api_key="test-file-placeholder")
    )
    save_settings(
        LlmSettingsUpdate(base_url="https://file.example/v1", model="other-model", api_key="")
    )
    assert resolve_config().api_key == "test-file-placeholder"
    assert resolve_config().model == "other-model"
    stored = json.loads((tmp_path / "llm.json").read_text(encoding="utf-8"))
    assert stored["api_key"] == "test-file-placeholder"


def test_blank_key_without_any_key_is_rejected(tmp_path, monkeypatch):
    _isolate(monkeypatch, tmp_path)
    monkeypatch.setenv("LLM_API_KEY", "")
    with pytest.raises(LlmSettingsError):
        save_settings(LlmSettingsUpdate(base_url="https://file.example/v1", model="m", api_key=""))


def test_bad_url_is_rejected(tmp_path, monkeypatch):
    _isolate(monkeypatch, tmp_path)
    with pytest.raises(LlmSettingsError):
        save_settings(LlmSettingsUpdate(base_url="ftp://example", model="m", api_key="k"))


def test_missing_file_uses_env(tmp_path, monkeypatch):
    _isolate(monkeypatch, tmp_path)
    config = resolve_config()
    assert config.api_key == "env-key"
    assert public_view()["source"] == "env"
    assert "api_key" not in public_view()


def test_api_put_get_does_not_echo_key_and_clears_client(tmp_path, monkeypatch):
    _isolate(monkeypatch, tmp_path)
    app = create_app(log_query_port=_Port(), llm_client=object())
    client = TestClient(app)
    saved = client.put(
        "/api/settings/llm",
        json={
            "base_url": "https://example.com/v1",
            "model": "demo",
            "timeout_seconds": 20,
            "api_key": "secret-value",
        },
    )
    assert saved.status_code == 200
    assert "secret-value" not in saved.text
    assert saved.json()["api_key_set"] is True
    assert app.state.llm_client is None
    fetched = client.get("/api/settings/llm")
    assert fetched.status_code == 200
    assert "secret-value" not in fetched.text
    assert fetched.json()["model"] == "demo"


def test_api_rejects_bad_url(tmp_path, monkeypatch):
    _isolate(monkeypatch, tmp_path)
    app = create_app(log_query_port=_Port(), llm_client=object())
    response = TestClient(app).put(
        "/api/settings/llm",
        json={"base_url": "notaurl", "model": "demo", "api_key": "k"},
    )
    assert response.status_code == 400
    assert "http" in response.json()["detail"]
