"""Grafana webhook → 查询条件映射、去重、通知。"""

from datetime import datetime, timezone

from log_agent.alerts import AlertService, AlertSettings, AlertStore
from log_agent.analyzer import AnalysisReport
from log_agent.notify import NotificationEvent
from log_query import LogQueryRequest


class FakeAnalyzer:
    def __init__(self, report=None, error=None):
        self.report = report or AnalysisReport(
            summary="too many errors",
            suspected_cause="null",
            evidence=["ERROR"],
            recommendations=["check service"],
            confidence="medium",
        )
        self.error = error
        self.calls = []

    def analyze(self, log_text, query, question):
        self.calls.append({"log_text": log_text, "query": query, "question": question})
        if self.error is not None:
            raise self.error
        return self.report


class RecordingNotifier:
    def __init__(self, error=None):
        self.events = []
        self.error = error

    def notify(self, event: NotificationEvent):
        if self.error is not None:
            raise self.error
        self.events.append(event)


def _firing_payload(**alert_overrides):
    alert = {
        "status": "firing",
        "labels": {
            "alertname": "TooManyErrors",
            "service": "gateway",
            "environment": "prod",
        },
        "annotations": {"summary": "too many ERROR logs"},
        "startsAt": "2026-09-01T07:00:00Z",
        "fingerprint": "fp1",
    }
    alert.update(alert_overrides)
    return {"status": "firing", "alerts": [alert]}


# 冻结在告警 startsAt 之后，避免时间窗 end 早于 start。
NOW = datetime(2026, 9, 1, 8, 0, 0, tzinfo=timezone.utc).timestamp()


def _service(*, analyzer=None, notifier=None, settings=None, now=NOW):
    analyzer = analyzer or FakeAnalyzer()
    notifier = notifier or RecordingNotifier()
    settings = settings or AlertSettings(
        lookback="15m",
        text_contains="ERROR",
        cooldown_seconds=600,
        store_max=100,
    )
    return AlertService(
        analyzer=analyzer,
        notifier=notifier,
        settings=settings,
        store=AlertStore(max_size=settings.store_max),
        clock=lambda: now,
    ), analyzer, notifier


def test_firing_alert_calls_analyzer_and_notifier():
    service, analyzer, notifier = _service()
    result = service.handle_grafana(_firing_payload())
    assert len(result.results) == 1
    item = result.results[0]
    assert item.fingerprint == "fp1"
    assert item.skipped is None
    assert item.report.summary == "too many errors"
    assert len(analyzer.calls) == 1
    query: LogQueryRequest = analyzer.calls[0]["query"]
    assert query.service == "gateway"
    assert query.environment == "prod"
    assert query.text_contains == "ERROR"
    assert "06:45:00" in query.start
    assert "08:00:00" in query.end
    assert len(notifier.events) == 1
    assert notifier.events[0].fingerprint == "fp1"
    assert notifier.events[0].skipped is None


def test_annotation_text_contains_overrides_default_filter():
    service, analyzer, _notifier = _service()
    payload = _firing_payload(
        annotations={"summary": "timeouts", "text_contains": "timeout"},
    )
    service.handle_grafana(payload)
    assert analyzer.calls[0]["query"].text_contains == "timeout"


def test_resolved_alert_does_not_analyze_or_notify():
    service, analyzer, notifier = _service()
    payload = {
        "status": "resolved",
        "alerts": [
            {
                "status": "resolved",
                "labels": {"alertname": "TooManyErrors", "service": "gateway"},
                "fingerprint": "fp1",
                "startsAt": "2026-09-01T07:00:00Z",
            }
        ],
    }
    result = service.handle_grafana(payload)
    assert result.results == []
    assert analyzer.calls == []
    assert notifier.events == []


def test_no_stream_selector_skips_loki_and_notifies():
    service, analyzer, notifier = _service()
    payload = _firing_payload(labels={"alertname": "TooManyErrors"})
    result = service.handle_grafana(payload)
    assert result.results[0].skipped == "no_selector"
    assert analyzer.calls == []
    assert notifier.events[0].skipped == "no_selector"


def test_same_fingerprint_within_cooldown_skips_analyze():
    analyzer = FakeAnalyzer()
    notifier = RecordingNotifier()
    settings = AlertSettings(lookback="15m", text_contains="ERROR", cooldown_seconds=60, store_max=10)
    clock = {"now": 1_000.0}

    service = AlertService(
        analyzer=analyzer,
        notifier=notifier,
        settings=settings,
        store=AlertStore(max_size=10),
        clock=lambda: clock["now"],
    )
    first = service.handle_grafana(_firing_payload())
    clock["now"] = 1_030.0
    second = service.handle_grafana(_firing_payload())

    assert len(analyzer.calls) == 1
    assert first.results[0].skipped is None
    assert second.results[0].skipped == "cooldown"
    assert second.results[0].report.summary == "too many errors"
    assert notifier.events[1].skipped == "cooldown"


def test_same_fingerprint_after_cooldown_analyzes_again():
    analyzer = FakeAnalyzer()
    settings = AlertSettings(lookback="15m", text_contains="ERROR", cooldown_seconds=60, store_max=10)
    clock = {"now": 1_000.0}
    service = AlertService(
        analyzer=analyzer,
        notifier=RecordingNotifier(),
        settings=settings,
        store=AlertStore(max_size=10),
        clock=lambda: clock["now"],
    )
    service.handle_grafana(_firing_payload())
    clock["now"] = 1_061.0
    service.handle_grafana(_firing_payload())
    assert len(analyzer.calls) == 2


def test_get_record_returns_last_report():
    service, _analyzer, _notifier = _service()
    service.handle_grafana(_firing_payload())
    record = service.get_record("fp1")
    assert record is not None
    assert record.report.summary == "too many errors"
    assert service.get_record("missing") is None


def test_notify_error_is_swallowed():
    analyzer = FakeAnalyzer()
    notifier = RecordingNotifier(error=RuntimeError("dingtalk down"))
    service = AlertService(
        analyzer=analyzer,
        notifier=notifier,
        settings=AlertSettings(lookback="15m", text_contains="ERROR", cooldown_seconds=600, store_max=10),
        store=AlertStore(max_size=10),
        clock=lambda: 1_000.0,
    )
    result = service.handle_grafana(_firing_payload())
    assert result.results[0].report.summary == "too many errors"


def test_settings_read_cooldown_from_env(monkeypatch):
    monkeypatch.setenv("ALERT_ANALYZE_COOLDOWN_SECONDS", "42")
    monkeypatch.setenv("ALERT_LOOKBACK", "30m")
    monkeypatch.setenv("ALERT_TEXT_CONTAINS", "Exception")
    settings = AlertSettings.from_env()
    assert settings.cooldown_seconds == 42
    assert settings.lookback == "30m"
    assert settings.text_contains == "Exception"


def test_store_evicts_oldest_when_over_max():
    store = AlertStore(max_size=2)
    now = datetime.fromtimestamp(1_000, tz=timezone.utc)
    for fingerprint in ("a", "b", "c"):
        store.put(
            type("Rec", (), {"fingerprint": fingerprint, "handled_at": now})()
        )
    assert store.get("a") is None
    assert store.get("b") is not None
    assert store.get("c") is not None
