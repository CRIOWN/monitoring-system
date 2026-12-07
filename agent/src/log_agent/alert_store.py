"""把告警分析报告落到 SQLite。进程重启后仍可按时间查询。"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
from pathlib import Path

from log_agent.alerts import AlertRecord

logger = logging.getLogger(__name__)


def default_alert_db_path() -> str:
    """默认写到仓库 data 目录。该目录已在 gitignore 里。"""
    configured = os.environ.get("ALERT_DB_PATH", "").strip()
    if configured:
        return configured
    root = Path(__file__).resolve().parents[3]
    return str(root / "data" / "alerts.sqlite")


class SqliteAlertStore:
    """每次处理追加一行，不按 fingerprint 覆盖。get 仍返回该指纹的最新一条，供冷却判断。"""

    def __init__(self, path: str, max_size: int = 5000):
        self._path = path
        self._max_size = max(1, max_size)
        self._lock = threading.Lock()
        folder = os.path.dirname(path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS alert_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    fingerprint TEXT NOT NULL,
                    handled_at TEXT NOT NULL,
                    title TEXT NOT NULL,
                    skipped TEXT,
                    labels_json TEXT NOT NULL,
                    report_json TEXT
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_alert_fp ON alert_events(fingerprint, id)"
            )

    def get(self, fingerprint: str):
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM alert_events
                WHERE fingerprint = ?
                ORDER BY id DESC
                LIMIT 1
                """,
                (fingerprint,),
            ).fetchone()
        return _row_to_record(row) if row is not None else None

    def list_recent(self) -> list:
        """新的在前，最多 max_size 条。历史查询在这之上再过滤。"""
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM alert_events ORDER BY id DESC LIMIT ?",
                (self._max_size,),
            ).fetchall()
        return [_row_to_record(row) for row in rows]

    def put(self, record) -> None:
        self.put_with_repair(record)

    def put_with_repair(self, record, enqueue=None) -> None:
        if not isinstance(record, AlertRecord):
            logger.warning("sqlite alert store ignored non-record fingerprint=%s", getattr(record, "fingerprint", ""))
            return
        payload = record.model_dump(mode="json")
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO alert_events
                    (fingerprint, handled_at, title, skipped, labels_json, report_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    record.fingerprint,
                    payload["handled_at"],
                    record.title,
                    record.skipped,
                    json.dumps(payload.get("labels") or {}, ensure_ascii=False),
                    json.dumps(payload["report"], ensure_ascii=False) if payload.get("report") is not None else None,
                ),
            )
            conn.execute(
                """
                DELETE FROM alert_events
                WHERE id NOT IN (
                    SELECT id FROM alert_events ORDER BY id DESC LIMIT ?
                )
                """,
                (self._max_size,),
            )
            if enqueue is not None:
                enqueue(conn)
        logger.info("alert stored fingerprint=%s title=%s", record.fingerprint, record.title)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path)
        conn.row_factory = sqlite3.Row
        return conn


def _row_to_record(row: sqlite3.Row) -> AlertRecord:
    report = json.loads(row["report_json"]) if row["report_json"] else None
    return AlertRecord.model_validate(
        {
            "fingerprint": row["fingerprint"],
            "skipped": row["skipped"],
            "labels": json.loads(row["labels_json"] or "{}"),
            "title": row["title"],
            "report": report,
            "handled_at": row["handled_at"],
        }
    )
