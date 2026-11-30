"""分析邮件只在有项目收件人、并且这次真的分析完时发送。"""

from pathlib import Path

from log_agent.analyzer import AnalysisReport
from log_agent.mailer import maybe_send_analysis_mail
from log_agent.runtime_settings import MailItem, RuntimeSettingsStore


def _report(**overrides) -> AnalysisReport:
    payload = {
        "summary": "空指针",
        "suspected_cause": "未判空",
        "evidence": ["ERROR at Foo.bar"],
        "recommendations": ["看 Foo.bar"],
        "confidence": "medium",
    }
    payload.update(overrides)
    return AnalysisReport(**payload)


def test_sends_report_to_the_project_address(tmp_path: Path):
    store = RuntimeSettingsStore(str(tmp_path / "app.sqlite"))
    store.save_mail([MailItem(project="example-app", address="owner@example.com")])
    sent = {}

    def capture(*, subject, body, to_address):
        sent["subject"] = subject
        sent["body"] = body
        sent["to"] = to_address

    maybe_send_analysis_mail(
        project="example-app",
        service="example-service",
        title="Example ERROR",
        report=_report(),
        store=store,
        send=capture,
    )
    assert sent["to"] == "owner@example.com"
    assert "Example ERROR" in sent["subject"]
    assert "空指针" in sent["body"]
    assert "ERROR at Foo.bar" in sent["body"]
    assert "example-service" in sent["body"]


def test_skips_when_project_has_no_address_or_llm_was_skipped(tmp_path: Path):
    store = RuntimeSettingsStore(str(tmp_path / "app.sqlite"))
    store.save_mail([])
    calls = []
    maybe_send_analysis_mail(
        project="example-app",
        service="example-service",
        title="x",
        report=_report(),
        store=store,
        send=lambda **kwargs: calls.append(kwargs),
    )
    maybe_send_analysis_mail(
        project="example-app",
        service="example-service",
        title="x",
        report=_report(llm_skipped=True, summary="没有可用于分析的日志"),
        store=store,
        send=lambda **kwargs: calls.append(kwargs),
    )
    assert calls == []
