"""源码目录和项目邮箱落在 SQLite，默认不带个人数据。"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from log_agent.api.app import create_app
from log_agent.runtime_settings import (
    CodeRoot,
    MailItem,
    RuntimeSettingsStore,
    SettingsError,
)


def test_first_open_has_no_personal_defaults_and_keeps_saved_changes(tmp_path: Path):
    path = str(tmp_path / "app.sqlite")
    first = RuntimeSettingsStore(path)
    assert first.code_lookup_view() == {"enabled": False, "roots": []}
    assert first.mail_view() == {"items": []}
    first.save_mail([MailItem(project="example-app", address="ops@example.com")])
    first.save_code_lookup(True, [CodeRoot(service="example-service", root_path="/srv/example")])
    second = RuntimeSettingsStore(path)
    assert second.mail_view()["items"] == [{"project": "example-app", "address": "ops@example.com"}]
    assert second.code_lookup_view() == {"enabled": True, "roots": [{"service": "example-service", "root_path": "/srv/example"}]}


def test_save_code_lookup_replaces_rows_and_drops_duplicates(tmp_path: Path):
    store = RuntimeSettingsStore(str(tmp_path / "app.sqlite"))
    saved = store.save_code_lookup(
        True,
        [
            CodeRoot(service="demo", root_path="D:/one"),
            CodeRoot(service="demo", root_path="D:/one"),
            CodeRoot(service="demo", root_path="D:/two"),
            CodeRoot(service="  ", root_path=""),
        ],
    )
    assert saved["enabled"] is True
    assert saved["roots"] == [
        {"service": "demo", "root_path": "D:/one"},
        {"service": "demo", "root_path": "D:/two"},
    ]


def test_half_filled_root_is_rejected(tmp_path: Path):
    store = RuntimeSettingsStore(str(tmp_path / "app.sqlite"))
    with pytest.raises(SettingsError):
        store.save_code_lookup(True, [CodeRoot(service="demo", root_path="")])


def test_mail_rejects_bad_address_and_keeps_last_project(tmp_path: Path):
    store = RuntimeSettingsStore(str(tmp_path / "app.sqlite"))
    with pytest.raises(SettingsError):
        store.save_mail([MailItem(project="example-app", address="not-an-email")])
    saved = store.save_mail(
        [
            MailItem(project="example-app", address="a@example.com"),
            MailItem(project="example-app", address="b@example.com"),
        ]
    )
    assert saved["items"] == [{"project": "example-app", "address": "b@example.com"}]
    assert store.address_for("example-app") == "b@example.com"
    assert store.address_for("missing") == ""


def test_api_roundtrip_hides_nothing_and_rejects_bad_email():
    app = create_app(log_query_port=object(), llm_client=object())
    client = TestClient(app)
    saved = client.put(
        "/api/settings/code-lookup",
        json={"enabled": False, "roots": [{"service": "demo", "root_path": "D:/src"}]},
    )
    assert saved.status_code == 200
    assert saved.json()["enabled"] is False
    assert client.get("/api/settings/code-lookup").json()["roots"][0]["service"] == "demo"
    rejected = client.put(
        "/api/settings/mail",
        json={"items": [{"project": "demo", "address": "bad"}]},
    )
    assert rejected.status_code == 400
    assert "email" in rejected.json()["detail"]
