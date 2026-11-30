"""出站通知端口：分析完成后的挂钩，本期只打日志，以后可接钉钉。"""

from log_agent.notify import LogNotificationAdapter, NotificationEvent


class RecordingNotifier:
    def __init__(self):
        self.events = []

    def notify(self, event):
        self.events.append(event)


def test_log_notification_adapter_does_not_raise():
    adapter = LogNotificationAdapter()
    adapter.notify(
        NotificationEvent(
            source="grafana",
            fingerprint="abc",
            title="TooManyErrors",
            labels={"service": "gateway"},
            skipped=None,
            report=None,
        )
    )


def test_notifier_protocol_is_callable_by_duck_typing():
    recorder = RecordingNotifier()
    event = NotificationEvent(
        source="grafana",
        fingerprint="fp1",
        title="t",
        labels={},
        skipped="cooldown",
        report=None,
    )
    recorder.notify(event)
    assert recorder.events[0].fingerprint == "fp1"
    assert recorder.events[0].skipped == "cooldown"
