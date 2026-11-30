"""告警历史落在 SQLite 里，重启后还能按项目和关键字查到。"""

from datetime import datetime, timezone

from fastapi.testclient import TestClient

from log_agent.alert_store import SqliteAlertStore
from log_agent.alerts import AlertRecord, AlertService, AlertSettings
from log_agent.analyzer import AnalysisReport
from log_agent.api.app import create_app
from log_agent.notify import NotificationEvent


class FakeAnalyzer:
    def analyze(self, log_text, query, question):
        return AnalysisReport(
            summary="too many errors",
            suspected_cause="null",
            evidence=["ERROR at Foo"],
            recommendations=["check service"],
            confidence="medium",
        )


class RecordingNotifier:
    def notify(self, event: NotificationEvent):
        return None


def _record(fingerprint: str, minute: int, summary: str) -> AlertRecord:
    return AlertRecord(
        fingerprint=fingerprint,
        title="TooManyErrors",
        labels={"project": "example-app", "service": "example-service"},
        report=AnalysisReport(
            summary=summary,
            suspected_cause="disk",
            evidence=["line"],
            recommendations=["retry"],
            confidence="low",
        ),
        handled_at=datetime(2026, 10, 25, 10, minute, tzinfo=timezone.utc),
    )


def test_sqlite_keeps_history_across_reopen(tmp_path):
    path = tmp_path / "alerts.sqlite"
    store = SqliteAlertStore(str(path), max_size=10)
    store.put(_record("fp1", 1, "first"))
    store.put(_record("fp1", 2, "second"))
    reopened = SqliteAlertStore(str(path), max_size=10)
    latest = reopened.get("fp1")
    assert latest.report.summary == "second"
    summaries = [item.report.summary for item in reopened.list_recent()]
    assert summaries == ["second", "first"]


def test_list_records_filters_keyword_and_project(tmp_path):
    store = SqliteAlertStore(str(tmp_path / "alerts.sqlite"), max_size=10)
    store.put(_record("fp1", 1, "timeout on checkout"))
    other = _record("fp2", 3, "unrelated")
    other.labels = {"project": "monitoring-system"}
    store.put(other)
    service = AlertService(
        analyzer=FakeAnalyzer(),
        notifier=RecordingNotifier(),
        settings=AlertSettings(),
        store=store,
        clock=lambda: 1_000.0,
    )
    matched = service.list_records("example-app", keyword="checkout")
    assert [item.report.summary for item in matched] == ["timeout on checkout"]
    assert service.list_records("example-app", keyword="missing") == []


def test_alerts_api_returns_saved_report(tmp_path, monkeypatch):
    monkeypatch.setenv("ALERT_DB_PATH", str(tmp_path / "from-env.sqlite"))
    store = SqliteAlertStore(str(tmp_path / "api.sqlite"), max_size=10)
    store.put(_record("fp1", 5, "saved report"))
    service = AlertService(
        analyzer=FakeAnalyzer(),
        notifier=RecordingNotifier(),
        settings=AlertSettings(),
        store=store,
        clock=lambda: 1_000.0,
    )
    response = TestClient(create_app(alert_service=service)).get(
        "/api/alerts",
        params={"project": "example-app", "keyword": "saved"},
    )
    assert response.status_code == 200
    item = response.json()["items"][0]
    assert item["report"]["summary"] == "saved report"
    assert item["report"]["suspected_cause"] == "disk"
    assert item["report"]["evidence"] == ["line"]
