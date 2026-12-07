from __future__ import annotations

import json
import sqlite3
import time
import uuid
from contextlib import contextmanager

from .models import RepairProject

ACTIVE = ('preparing', 'repairing', 'testing', 'pushing')
TERMINAL = ('pushed', 'failed', 'needs_review', 'cancelled')


class RepairStore:
    def __init__(self, path: str | None = None):
        if path is None:
            from log_agent.alert_store import default_alert_db_path
            path = default_alert_db_path()
        from pathlib import Path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self.connect() as conn:
            conn.executescript('''
                CREATE TABLE IF NOT EXISTS repair_projects (project TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS repair_tasks (
                  id TEXT PRIMARY KEY, dedupe_key TEXT NOT NULL UNIQUE, project TEXT NOT NULL,
                  fingerprint TEXT NOT NULL, status TEXT NOT NULL, updated_at REAL NOT NULL,
                  lease_until REAL NOT NULL DEFAULT 0, payload TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS repair_task_status ON repair_tasks(status,updated_at);
                CREATE TABLE IF NOT EXISTS repair_worker_state (id INTEGER PRIMARY KEY, heartbeat REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS git_credentials (
                  id TEXT PRIMARY KEY, name TEXT NOT NULL, username TEXT NOT NULL,
                  repository TEXT NOT NULL, created_at REAL NOT NULL, secret BLOB NOT NULL);
                CREATE TABLE IF NOT EXISTS local_agents (id TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS repair_metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            ''')

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def save_project(self, config: RepairProject) -> RepairProject:
        with self.connect() as conn:
            conn.execute('INSERT OR REPLACE INTO repair_projects VALUES (?,?)', (config.project, config.model_dump_json()))
        return config

    def get_project(self, project: str) -> RepairProject | None:
        with self.connect() as conn:
            row = conn.execute('SELECT payload FROM repair_projects WHERE project=?', (project,)).fetchone()
        return RepairProject.model_validate_json(row[0]) if row else None

    def list_projects(self) -> list[RepairProject]:
        with self.connect() as conn:
            return [RepairProject.model_validate_json(r[0]) for r in conn.execute('SELECT payload FROM repair_projects ORDER BY project')]

    def enqueue(self, config, fingerprint, title, report, service, *, parent_id='', connection=None, expected_base_sha=''):
        import hashlib
        key = hashlib.sha256(f'{config.project}\0{fingerprint}\0{config.revision()}\0{parent_id}\0{expected_base_sha}'.encode()).hexdigest()
        now = time.time()
        job = dict(id=uuid.uuid4().hex, project=config.project, fingerprint=fingerprint, title=title,
                   service=service, report=report, config=config.model_dump(), status='queued',
                   created_at=now, updated_at=now, base_sha='', commit_sha='', branch='', branch_url='',
                   files=[], test_results=[], error='', parent_id=parent_id,
                   expected_base_sha=expected_base_sha, recheck_requested=False)
        def insert(conn):
            from .agents import resolve_snapshot
            try:
                job['agent_snapshot'] = resolve_snapshot(conn,config.agent_id)
            except ValueError as exc:
                job.update(status='needs_review',error=str(exc),agent_snapshot={'id':config.agent_id,'error':str(exc)})
            conn.execute('INSERT OR IGNORE INTO repair_tasks VALUES (?,?,?,?,?,?,?,?)',
                         (job['id'], key, config.project, fingerprint, job['status'], now, 0, json.dumps(job, ensure_ascii=False)))
            existing = json.loads(conn.execute('SELECT payload FROM repair_tasks WHERE dedupe_key=?', (key,)).fetchone()[0])
            if existing['id'] != job['id'] and existing['status'] == 'pushed' and not expected_base_sha:
                existing['recheck_requested'] = True
                existing['recheck_report'] = report
                existing['recheck_service'] = service
                existing['recheck_title'] = title
                self._write(conn, existing)
            return existing
        if connection is not None:
            return insert(connection)
        with self.connect() as conn:
            return insert(conn)

    def get(self, job_id):
        with self.connect() as conn:
            row = conn.execute('SELECT payload FROM repair_tasks WHERE id=?', (job_id,)).fetchone()
        if row is None:
            raise ValueError('修复任务不存在')
        return json.loads(row[0])

    def list_tasks(self, project='', fingerprint='', limit=100):
        with self.connect() as conn:
            rows = conn.execute('''SELECT payload FROM repair_tasks WHERE (?='' OR project=?)
                AND (?='' OR fingerprint=?) ORDER BY rowid DESC LIMIT ?''',
                (project, project, fingerprint, fingerprint, min(max(limit, 1), 200)))
            return [json.loads(row[0]) for row in rows]

    def _write(self, conn, job, *, lease_until=None):
        job['updated_at'] = time.time()
        conn.execute('UPDATE repair_tasks SET status=?,updated_at=?,payload=? WHERE id=?',
                     (job['status'], job['updated_at'], json.dumps(job, ensure_ascii=False), job['id']))
        if lease_until is not None:
            conn.execute('UPDATE repair_tasks SET lease_until=? WHERE id=?', (lease_until, job['id']))
        return job

    def update(self, job_id, **changes):
        with self.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT payload FROM repair_tasks WHERE id=?', (job_id,)).fetchone()
            if row is None:
                raise ValueError('修复任务不存在')
            job = json.loads(row[0])
            if job['status'] == 'cancelled':
                return job
            job.update(changes)
            return self._write(conn, job)

    def claim(self, lease_seconds=14400):
        with self.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute("SELECT payload FROM repair_tasks WHERE status='queued' ORDER BY updated_at LIMIT 1").fetchone()
            if row is None:
                return None
            job = json.loads(row[0])
            job['status'] = 'preparing'
            return self._write(conn, job, lease_until=time.time()+lease_seconds)

    def cancel(self, job_id):
        with self.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT payload FROM repair_tasks WHERE id=?', (job_id,)).fetchone()
            if row is None:
                raise ValueError('修复任务不存在')
            job = json.loads(row[0])
            if job.get('commit_sha') and job.get('branch'):
                raise ValueError('任务可能已推送，请先核对远端，不能通过取消跳过确认')
            if job['status'] in ('pushing', 'pushed'):
                raise ValueError('任务已进入推送阶段，不能取消')
            job['status'] = 'cancelled'
            return self._write(conn, job)

    def retry(self, job_id, *, remote_absent=False):
        job = self.get(job_id)
        if job['status'] not in ('failed', 'needs_review', 'cancelled'):
            raise ValueError('只能重试失败、中断或取消的任务')
        if job.get('commit_sha') and job.get('branch') and not remote_absent:
            raise ValueError('请先核对原远端分支和提交，避免重复推送')
        config = self.get_project(job['project'])
        if config is None or not config.enabled:
            raise ValueError('请先启用该项目的自动修复配置')
        if config.services and job['service'] not in config.services:
            raise ValueError('该服务已不在项目自动修复范围内')
        if config.business_rules != job['config'].get('business_rules', []):
            raise ValueError('业务分类规则已变更，请先重新分析告警')
        return self.enqueue(config, job['fingerprint'], job['title'], job['report'], job['service'], parent_id=job_id)

    def recover_expired(self, now=None):
        now = time.time() if now is None else now
        with self.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            rows = conn.execute("SELECT payload FROM repair_tasks WHERE lease_until>0 AND lease_until<? AND status IN ('preparing','repairing','testing','pushing')", (now,)).fetchall()
            for row in rows:
                job = json.loads(row[0])
                job.update(status='needs_review', error='执行租约已过期，请核对远端分支后显式重试')
                self._write(conn, job, lease_until=0)

    def begin_push(self, job_id, revision, commit, *, verify_agent=False):
        with self.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            job = json.loads(conn.execute('SELECT payload FROM repair_tasks WHERE id=?', (job_id,)).fetchone()[0])
            row = conn.execute('SELECT payload FROM repair_projects WHERE project=?', (job['project'],)).fetchone()
            config = RepairProject.model_validate_json(row[0]) if row else None
            if job['status'] == 'cancelled':
                from .runner import Cancelled
                raise Cancelled('任务已取消')
            if config is None or not config.enabled or config.revision() != revision:
                raise ValueError('项目配置已变化或已停用')
            if verify_agent:
                from .agents import builtin_codex, resolve_snapshot, validate_agent_snapshot
                snapshot = job.get('agent_snapshot') or builtin_codex()
                validate_agent_snapshot(snapshot,resolve_snapshot(conn,snapshot['id']),require_verified=True)
            job.update(status='pushing', commit_sha=commit)
            return self._write(conn, job)

    def heartbeat(self):
        with self.connect() as conn:
            conn.execute('INSERT OR REPLACE INTO repair_worker_state VALUES (1,?)', (time.time(),))

    def worker_state(self):
        with self.connect() as conn:
            row = conn.execute('SELECT heartbeat FROM repair_worker_state WHERE id=1').fetchone()
        stamp = row[0] if row else None
        return dict(heartbeat_at=stamp, online=bool(stamp and time.time()-stamp < 20))

    def claim_recheck(self):
        with self.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            rows = conn.execute("SELECT payload FROM repair_tasks WHERE status='pushed' ORDER BY updated_at").fetchall()
            for row in rows:
                job = json.loads(row[0])
                if job.get('recheck_requested'):
                    job['recheck_requested'] = False
                    return self._write(conn, job)
        return None

    def confirm_push(self, job_id, commit_sha, branch_url):
        with self.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT payload FROM repair_tasks WHERE id=?', (job_id,)).fetchone()
            job = json.loads(row[0])
            if job.get('commit_sha') != commit_sha or job['status'] not in ('needs_review','failed','cancelled','pushed'):
                raise ValueError('任务状态已变化，请重新读取后核对远端')
            job.update(status='pushed', error='', branch_url=branch_url)
            return self._write(conn, job)
