"""历史读取不应依赖新一次分析所需的模型或 Loki 配置。"""

from datetime import datetime, timezone

from fastapi.testclient import TestClient

from log_agent.alert_store import SqliteAlertStore
from log_agent.alerts import AlertRecord
from log_agent.api.app import create_app


def test_alert_history_is_readable_without_model_or_loki(tmp_path, monkeypatch):
    path = str(tmp_path / "history.sqlite")
    monkeypatch.setenv("ALERT_DB_PATH", path)
    monkeypatch.setenv("LLM_SETTINGS_PATH", str(tmp_path / "missing-llm.json"))
    for key in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "LOKI_URL"):
        monkeypatch.delenv(key, raising=False)
    store = SqliteAlertStore(path, max_size=10)
    store.put(AlertRecord(
        fingerprint="saved-before-restart",
        title="已保存告警",
        labels={"project": "demo"},
        handled_at=datetime.now(timezone.utc),
    ))
    client = TestClient(create_app())
    response = client.get("/api/alerts", params={"project": "demo"})
    assert response.status_code == 200
    assert response.json()["items"][0]["fingerprint"] == "saved-before-restart"
    detail = client.get("/api/alerts/saved-before-restart")
    assert detail.status_code == 200
    assert detail.json()["title"] == "已保存告警"
    assert client.get("/api/alerts/missing").status_code == 404
