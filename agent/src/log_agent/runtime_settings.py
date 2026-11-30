"""页面上改的源码查找和项目邮箱。存在告警同一个 SQLite 里。"""

from __future__ import annotations

import logging
import os
import sqlite3
from pathlib import Path

from pydantic import BaseModel

from log_agent.alert_store import default_alert_db_path
from log_agent.code_lookup import CodeLookupConfig, LocalJavaCodeLookup
from log_agent.grafana_settings import normalize_url

logger = logging.getLogger(__name__)

_SEED_KEY = "runtime_settings_seeded"


class SettingsError(Exception):
    """页面提交的配置不合法。"""


class CodeRoot(BaseModel):
    service: str
    root_path: str


class CodeLookupUpdate(BaseModel):
    enabled: bool
    roots: list[CodeRoot] = []


class MailItem(BaseModel):
    project: str
    address: str


class MailUpdate(BaseModel):
    items: list[MailItem] = []


class RuntimeSettingsStore:
    """读写源码开关、源码目录和项目邮箱。默认不预置源码目录或邮件收件人。"""

    def __init__(self, path: str | None = None):
        self._path = path or default_alert_db_path()
        folder = Path(self._path).parent
        if str(folder):
            folder.mkdir(parents=True, exist_ok=True)
        self._ensure()

    def code_lookup_view(self) -> dict:
        """给页面和接口看的源码配置。"""
        with self._connect() as conn:
            enabled = _enabled(conn)
            rows = conn.execute(
                "SELECT service, root_path FROM code_lookup_root ORDER BY id"
            ).fetchall()
        return {
            "enabled": enabled,
            "roots": [{"service": row["service"], "root_path": row["root_path"]} for row in rows],
        }

    def save_code_lookup(self, enabled: bool, roots: list[CodeRoot]) -> dict:
        """整表替换源码目录。空行丢掉，重复的服务加目录只留一条。"""
        cleaned = _clean_roots(roots)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "INSERT INTO code_lookup_setting (id, enabled) VALUES (1, ?) "
                "ON CONFLICT(id) DO UPDATE SET enabled = excluded.enabled",
                (1 if enabled else 0,),
            )
            conn.execute("DELETE FROM code_lookup_root")
            conn.executemany(
                "INSERT INTO code_lookup_root (service, root_path) VALUES (?, ?)",
                cleaned,
            )
        return self.code_lookup_view()

    def mail_view(self) -> dict:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT project, address FROM project_mail ORDER BY project"
            ).fetchall()
        return {"items": [{"project": row["project"], "address": row["address"]} for row in rows]}

    def save_mail(self, items: list[MailItem]) -> dict:
        """整表替换项目邮箱。同一项目重复出现时保留最后一行。"""
        cleaned = _clean_mail(items)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM project_mail")
            conn.executemany(
                "INSERT INTO project_mail (project, address) VALUES (?, ?)",
                cleaned,
            )
        return self.mail_view()

    def address_for(self, project: str) -> str:
        name = (project or "").strip()
        if not name:
            return ""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT address FROM project_mail WHERE project = ?",
                (name,),
            ).fetchone()
        return str(row["address"]) if row else ""

    def grafana_view(self) -> dict:
        with self._connect() as conn:
            row = conn.execute("SELECT grafana_url, loki_url FROM grafana_integration WHERE id = 1").fetchone()
        if row is not None:
            return {"grafana_url": row["grafana_url"], "loki_url": row["loki_url"], "source": "database"}
        grafana_url = os.environ.get("GRAFANA_URL", "").strip() or os.environ.get("GRAFANA_ROOT_URL", "").strip()
        loki_url = os.environ.get("LOKI_URL", "").strip()
        return {
            "grafana_url": (grafana_url or "http://127.0.0.1:3000").rstrip("/"),
            "loki_url": (loki_url or "http://127.0.0.1:3100").rstrip("/"),
            "source": "environment" if grafana_url or loki_url else "default",
        }

    def save_grafana(self, grafana_url: str, loki_url: str) -> dict:
        grafana_url = normalize_url(grafana_url, "Grafana")
        loki_url = normalize_url(loki_url, "Loki")
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO grafana_integration (id, grafana_url, loki_url) VALUES (1, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET grafana_url=excluded.grafana_url, loki_url=excluded.loki_url",
                (grafana_url, loki_url),
            )
        return self.grafana_view()

    def _ensure(self) -> None:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            _create_tables(conn)
            _seed_if_needed(conn)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path, timeout=5)
        conn.row_factory = sqlite3.Row
        return conn


class DatabaseCodeLookup:
    """每次查找都读库，页面上刚保存的开关和目录立刻生效。"""

    def __init__(self, path: str | None = None):
        self._path = path

    def lookup(self, log_text: str, service: str | None) -> str:
        store = RuntimeSettingsStore(self._path or default_alert_db_path())
        view = store.code_lookup_view()
        grouped: dict[str, list[str]] = {}
        for row in view["roots"]:
            grouped.setdefault(row["service"], []).append(row["root_path"])
        config = CodeLookupConfig(enabled=bool(view["enabled"]), services=grouped)
        return LocalJavaCodeLookup(config).lookup(log_text, service)


def _create_tables(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS grafana_integration ("
        "id INTEGER PRIMARY KEY CHECK (id = 1), grafana_url TEXT NOT NULL, loki_url TEXT NOT NULL)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS app_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS code_lookup_setting (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            enabled INTEGER NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS code_lookup_root (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            service TEXT NOT NULL,
            root_path TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS project_mail (
            project TEXT PRIMARY KEY,
            address TEXT NOT NULL
        )
        """
    )


def _seed_if_needed(conn: sqlite3.Connection) -> None:
    """新库只初始化关闭的源码开关，不预置路径、服务或收件人。"""
    existing = conn.execute("SELECT value FROM app_meta WHERE key = ?", (_SEED_KEY,)).fetchone()
    if existing:
        return
    conn.execute("INSERT INTO code_lookup_setting (id, enabled) VALUES (1, 0) ON CONFLICT(id) DO NOTHING")
    conn.execute("INSERT INTO app_meta (key, value) VALUES (?, '1')", (_SEED_KEY,))


def _enabled(conn: sqlite3.Connection) -> bool:
    row = conn.execute("SELECT enabled FROM code_lookup_setting WHERE id = 1").fetchone()
    if row is None:
        return False
    return bool(row["enabled"])


def _clean_roots(roots: list[CodeRoot]) -> list[tuple[str, str]]:
    seen: set[tuple[str, str]] = set()
    cleaned: list[tuple[str, str]] = []
    for item in roots:
        service = item.service.strip()
        path = item.root_path.strip()
        if not service and not path:
            continue
        if not service or not path:
            raise SettingsError("service and root_path are required")
        key = (service, path)
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(key)
    return cleaned


def _clean_mail(items: list[MailItem]) -> list[tuple[str, str]]:
    by_project: dict[str, str] = {}
    for item in items:
        project = item.project.strip()
        address = item.address.strip()
        if not project and not address:
            continue
        if not project or not address:
            raise SettingsError("project and address are required")
        if not _looks_like_email(address):
            raise SettingsError("address must be an email")
        by_project[project] = address
    return sorted(by_project.items())


def _looks_like_email(value: str) -> bool:
    if " " in value or value.count("@") != 1:
        return False
    local, domain = value.split("@")
    return bool(local) and "." in domain and not domain.startswith(".") and not domain.endswith(".")
