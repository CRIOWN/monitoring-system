"""分析成功后按项目邮箱发一封纯文本报告。授权码只来自环境变量或仓库 .env。"""

from __future__ import annotations

import logging
import os
import smtplib
from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path

from log_agent.runtime_settings import RuntimeSettingsStore

logger = logging.getLogger(__name__)

_SMTP_KEYS = (
    "GRAFANA_SMTP_HOST",
    "GRAFANA_SMTP_USER",
    "GRAFANA_SMTP_PASSWORD",
    "GRAFANA_SMTP_FROM_ADDRESS",
    "GRAFANA_SMTP_FROM_NAME",
)
_BODY_LIMIT = 20000


@dataclass(frozen=True)
class SmtpConfig:
    host: str
    port: int
    user: str
    password: str
    from_address: str
    from_name: str


def maybe_send_analysis_mail(
    *,
    project: str | None,
    service: str | None,
    title: str,
    report,
    store: RuntimeSettingsStore | None = None,
    send=None,
) -> None:
    """有收件人才发。没有日志、没有项目、发信失败都不影响已经保存的报告。"""
    if report is None or getattr(report, "llm_skipped", False):
        return
    project_name = (project or "").strip()
    if not project_name:
        return
    try:
        settings = store or RuntimeSettingsStore()
        address = settings.address_for(project_name)
    except Exception as exc:
        logger.warning("analysis mail skipped: settings unreadable project=%s err=%s", project_name, exc)
        return
    if not address:
        return
    # 单测会注入 send。没注入时，pytest 进程不碰真实邮箱。
    if send is None and os.environ.get("PYTEST_CURRENT_TEST"):
        return
    body = _render_body(
        project=project_name,
        service=(service or "").strip(),
        title=(title or "").strip() or "日志分析",
        report=report,
    )
    subject = f"[{project_name}] {(title or report.summary or '日志分析').strip()}"
    if len(subject) > 120:
        subject = subject[:117] + "..."
    sender = send or _smtp_send
    try:
        sender(subject=subject, body=body, to_address=address)
    except Exception as exc:
        logger.warning("analysis mail failed project=%s to=%s err=%s", project_name, address, exc)
        return
    logger.info("analysis mail sent project=%s to=%s", project_name, address)


def load_smtp_config() -> SmtpConfig | None:
    """缺授权码就返回 None。先补仓库 .env 里还没进环境变量的项，不把密码写进日志。"""
    _fill_smtp_env()
    host_raw = os.environ.get("GRAFANA_SMTP_HOST", "").strip()
    user = os.environ.get("GRAFANA_SMTP_USER", "").strip()
    password = os.environ.get("GRAFANA_SMTP_PASSWORD", "").strip()
    from_address = os.environ.get("GRAFANA_SMTP_FROM_ADDRESS", "").strip() or user
    from_name = os.environ.get("GRAFANA_SMTP_FROM_NAME", "").strip() or "日志监控"
    if not host_raw or not user or not password or not from_address:
        return None
    host, port = _split_host(host_raw)
    return SmtpConfig(
        host=host,
        port=port,
        user=user,
        password=password,
        from_address=from_address,
        from_name=from_name,
    )


def _smtp_send(*, subject: str, body: str, to_address: str) -> None:
    config = load_smtp_config()
    if config is None:
        logger.warning("analysis mail skipped: smtp is not configured to=%s", to_address)
        return
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = formataddr((config.from_name, config.from_address))
    message["To"] = to_address
    message.set_content(body)
    if config.port == 465:
        with smtplib.SMTP_SSL(config.host, config.port, timeout=20) as smtp:
            smtp.login(config.user, config.password)
            smtp.send_message(message)
        return
    with smtplib.SMTP(config.host, config.port, timeout=20) as smtp:
        smtp.starttls()
        smtp.login(config.user, config.password)
        smtp.send_message(message)


def _render_body(*, project: str, service: str, title: str, report) -> str:
    when = datetime.now().astimezone().isoformat(timespec="seconds")
    evidence = getattr(report, "evidence", None) or []
    recommendations = getattr(report, "recommendations", None) or []
    lines = [
        f"项目：{project}",
        f"服务：{service or '-'}",
        f"时间：{when}",
        f"标题：{title}",
        "",
        "摘要",
        getattr(report, "summary", "") or "",
        "",
        "疑似原因",
        getattr(report, "suspected_cause", "") or "",
        "",
        "证据",
    ]
    if evidence:
        lines.extend(f"- {item}" for item in evidence)
    else:
        lines.append("- 无")
    lines.extend(["", "建议"])
    if recommendations:
        lines.extend(f"- {item}" for item in recommendations)
    else:
        lines.append("- 无")
    text = "\n".join(lines)
    if len(text) > _BODY_LIMIT:
        return text[:_BODY_LIMIT] + "\n...（内容已截断）"
    return text


def _fill_smtp_env() -> None:
    """只补还没设置的 GRAFANA_SMTP_*。测试进程不读仓库 .env，避免误发信。"""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return
    if all(os.environ.get(key, "").strip() for key in _SMTP_KEYS if key != "GRAFANA_SMTP_FROM_NAME"):
        return
    env_path = Path(__file__).resolve().parents[3] / ".env"
    if not env_path.is_file():
        return
    try:
        text = env_path.read_text(encoding="utf-8")
    except OSError as exc:
        logger.warning("smtp env file unreadable path=%s err=%s", env_path, exc)
        return
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key not in _SMTP_KEYS:
            continue
        if os.environ.get(key, "").strip():
            continue
        os.environ[key] = value.strip().strip('"').strip("'")


def _split_host(raw: str) -> tuple[str, int]:
    if raw.startswith("[") and "]" in raw:
        host, _, port_raw = raw[1:].partition("]")
        port_raw = port_raw[1:] if port_raw.startswith(":") else ""
    elif raw.count(":") == 1:
        host, port_raw = raw.split(":", 1)
    else:
        host, port_raw = raw, ""
    try:
        port = int(port_raw) if port_raw else 465
    except ValueError:
        port = 465
    return host.strip(), port
