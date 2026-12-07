from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import shutil
import time
from typing import Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .store import RepairStore
from .runner import RepairError, Runner, execution_env


class AgentUnavailable(ValueError):
    pass


class AgentProfile(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: str = ''
    name: str = Field(min_length=1,max_length=100)
    kind: Literal['codex','cursor','zcode','claude','opencode','custom']
    program: str = Field(min_length=1,max_length=2048)
    model: str = Field(default='',max_length=160)
    args: list[str] = Field(default_factory=list,max_length=40)
    enabled: bool = True

    @field_validator('id','name','program','model')
    @classmethod
    def text(cls,value,info):
        value = value.strip()
        if any(ord(c)<32 for c in value):
            raise ValueError('Agent 字段不能包含控制字符')
        if info.field_name == 'program' and not Path(value).is_absolute():
            raise ValueError('请选择 Agent 程序的绝对路径')
        return value

    @field_validator('args')
    @classmethod
    def arguments(cls,values):
        for value in values:
            if not value or len(value)>2000 or '\x00' in value:
                raise ValueError('Agent 参数格式无效')
            if re.match(r'(?i)^--?(api[-_]?key|token|password|secret|endpoint|dangerously|yolo|force|sandbox|permission)',value):
                raise ValueError('不能通过附加参数传递密钥、关闭隔离或绕过权限设置')
        return values

    @model_validator(mode='after')
    def fixed_adapter_permissions(self):
        if self.kind != 'custom' and self.args:
            raise ValueError('内置 Agent 适配器使用固定权限参数；如需其他 CLI 协议，请使用受信任的自定义入口')
        return self


def revision(profile,version=''):
    return hashlib.sha256(json.dumps([profile,version],sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def program_signature(profile):
    from .executors import program_argv
    paths = {Path(profile['program'])}
    paths.update(Path(value) for value in program_argv(profile['program'],profile['kind']) if Path(value).is_file())
    values = []
    for path in sorted(paths,key=str):
        stat = path.stat()
        with path.open('rb') as source:
            digest = hashlib.sha256(source.read(1024*1024)).hexdigest()
        values.append([str(path.resolve()),stat.st_size,stat.st_mtime_ns,digest])
    return hashlib.sha256(json.dumps(values).encode()).hexdigest()


def probe_version(profile):
    from .executors import program_argv
    output = Runner(timeout=10).run(program_argv(profile['program'],profile['kind'])+['--version'],
                                    env=execution_env(coding=True)).stdout
    match = re.search(r'\b\d+\.\d+(?:\.\d+)?(?:[-+][\w.-]+)?\b',output)
    return match[0] if match else 'unknown'


def validate_agent_snapshot(snapshot,current,*,require_verified=False):
    if current['revision'] != snapshot.get('revision'):
        raise AgentUnavailable('Agent 配置或版本已变化，请确认后重试任务')
    if require_verified and current.get('status') not in ('verified','legacy'):
        raise AgentUnavailable('该 Agent 尚未通过隔离试跑，请先在本地 Agent 管理中验证')
    try:
        actual = program_signature(current)
    except (OSError,ValueError,RepairError) as exc:
        raise AgentUnavailable('所选 Agent 程序不可用，请重新检查程序路径') from exc
    if snapshot.get('program_signature') and snapshot['program_signature'] != actual:
        raise AgentUnavailable('Agent 程序文件已变化，请重新检测和隔离试跑')
    if require_verified and current.get('status') != 'legacy' and not snapshot.get('program_signature'):
        raise AgentUnavailable('请重新检测和隔离试跑以验证 Agent 程序版本')
    if current['kind'] != 'custom' and current.get('status') != 'legacy' and current.get('version'):
        try:
            version = probe_version(current)
        except (OSError,ValueError,RepairError) as exc:
            raise AgentUnavailable('Agent 版本无法确认，请重新检测和试跑') from exc
        if version != snapshot.get('version'):
            raise AgentUnavailable('Agent 实际版本已变化，请重新检测和隔离试跑')
    return current


def builtin_codex():
    program = shutil.which('codex.exe') or shutil.which('codex.cmd') or shutil.which('codex') or ''
    profile = dict(id='builtin-codex',name='系统 Codex',kind='codex',program=program,model='',args=[],enabled=True)
    if program:
        try:
            profile['program_signature'] = program_signature(profile)
        except (OSError,ValueError,RepairError):
            pass
    return profile | dict(version='',status='legacy',revision=revision(profile))


def resolve_snapshot(conn,identifier=''):
    if not identifier:
        default = conn.execute("SELECT value FROM repair_metadata WHERE key='default_agent'").fetchone()
        if default is None:
            return builtin_codex()
        identifier = default[0]
    if identifier == 'builtin-codex':
        return builtin_codex()
    row = conn.execute('SELECT payload FROM local_agents WHERE id=?',(identifier,)).fetchone()
    if row is None:
        raise AgentUnavailable('所选或默认 Agent 已删除，请重新选择')
    data = json.loads(row[0])
    profile,health = data['profile'],data.get('health',{})
    if not profile.get('enabled'):
        raise AgentUnavailable('所选 Agent 已停用')
    return profile | health | {'revision':revision(profile,health.get('version',''))}


class AgentStore:
    def __init__(self,path=None):
        self.db = RepairStore(path)

    def list(self):
        with self.db.connect() as conn:
            default = conn.execute("SELECT value FROM repair_metadata WHERE key='default_agent'").fetchone()
            values = [json.loads(row[0]) for row in conn.execute('SELECT payload FROM local_agents ORDER BY rowid')]
        return [item['profile'] | item.get('health',{}) | {
            'revision':revision(item['profile'],item.get('health',{}).get('version','')),
            'is_default':bool(default and default[0]==item['profile']['id'])} for item in values]

    def save(self,body: AgentProfile):
        if not body.id:
            body = body.model_copy(update={'id':uuid.uuid4().hex})
        if body.id == 'builtin-codex':
            raise ValueError('系统兼容执行器不能直接编辑，请新增 Agent 配置')
        profile = body.model_dump()
        with self.db.connect() as conn:
            previous = conn.execute('SELECT payload FROM local_agents WHERE id=?',(body.id,)).fetchone()
            old = json.loads(previous[0]) if previous else None
            health = old.get('health',{}) if old and old['profile']==profile else {'status':'unchecked','version':'','checked_at':None,'last_error':''}
            conn.execute('INSERT OR REPLACE INTO local_agents VALUES (?,?)',(body.id,json.dumps({'profile':profile,'health':health},ensure_ascii=False)))
        return next(item for item in self.list() if item['id']==body.id)

    def snapshot(self,identifier=''):
        with self.db.connect() as conn:
            return resolve_snapshot(conn,identifier)

    def get(self,identifier):
        result = next((item for item in self.list() if item['id']==identifier),None)
        if result is None:
            raise AgentUnavailable('Agent 配置不存在')
        return result

    def validate_snapshot(self,snapshot,*,require_verified=False):
        current = self.snapshot(snapshot['id'])
        return validate_agent_snapshot(snapshot,current,require_verified=require_verified)

    def set_default(self,identifier):
        self.snapshot(identifier)
        with self.db.connect() as conn:
            conn.execute("INSERT OR REPLACE INTO repair_metadata VALUES ('default_agent',?)",(identifier,))

    def delete(self,identifier):
        with self.db.connect() as conn:
            if not conn.execute('DELETE FROM local_agents WHERE id=?',(identifier,)).rowcount:
                raise ValueError('Agent 配置不存在')

    def health(self,identifier,*,expected_revision=None,**health):
        with self.db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT payload FROM local_agents WHERE id=?',(identifier,)).fetchone()
            if row is None:
                raise AgentUnavailable('Agent 配置已删除')
            data = json.loads(row[0])
            if expected_revision and revision(data['profile'],data.get('health',{}).get('version','')) != expected_revision:
                raise AgentUnavailable('Agent 配置已变化，检查结果未保存，请重新检查')
            data.setdefault('health',{}).update(health,checked_at=time.time())
            if health.get('status') in ('version_ok','verified'):
                signature = program_signature(data['profile'])
                if health.get('program_signature') and health['program_signature'] != signature:
                    raise AgentUnavailable('Agent 程序在检查期间已变化，请重新验证')
                data['health']['program_signature'] = signature
            conn.execute('UPDATE local_agents SET payload=? WHERE id=?',(json.dumps(data,ensure_ascii=False),identifier))
        return next(item for item in self.list() if item['id']==identifier)

    def discover(self):
        names = {'codex':('codex.exe','codex.cmd','codex'), 'cursor':('cursor-agent.exe','cursor-agent.cmd','cursor-agent.ps1','cursor-agent'),
                 'zcode':('zcode.exe','zcode.cmd','zcode'), 'claude':('claude.exe','claude.cmd','claude'),
                 'opencode':('opencode.exe','opencode.cmd','opencode')}
        existing = {(item['kind'],item['program'].lower()) for item in self.list()}
        added = []
        for kind,candidates in names.items():
            program = next((shutil.which(name) for name in candidates if shutil.which(name)),None)
            if program and (kind,program.lower()) not in existing:
                added.append(self.save(AgentProfile(name=kind,kind=kind,program=str(Path(program).resolve()))))
        return added
