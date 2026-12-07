from __future__ import annotations

import hashlib
import json
import re
from pathlib import PurePosixPath
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator, model_validator


class RepairProject(BaseModel):
    project: str = Field(min_length=1, max_length=120)
    enabled: bool = False
    repository: str = Field(default='', max_length=2048)
    base_branch: str = 'main'
    credential_id: str = Field(default='',max_length=64)
    agent_id: str = Field(default='',max_length=64)
    services: list[str] = Field(default_factory=list, max_length=100)
    test_commands: list[list[str]] = Field(default_factory=list, max_length=10)
    allowed_paths: list[str] = Field(default_factory=lambda: ['src/', 'tests/'], max_length=50)
    business_rules: list[str] = Field(default_factory=list, max_length=100)
    commit_name: str = 'Monitoring Repair Bot'
    commit_email: str = 'noreply@users.noreply.github.com'
    timeout_seconds: int = Field(default=900, ge=30, le=3600)
    max_changed_files: int = Field(default=20, ge=1, le=100)

    @field_validator('project', 'commit_name', 'commit_email')
    @classmethod
    def identity(cls, value: str) -> str:
        value = value.strip()
        if not value or len(value) > 160 or any(ord(c) < 32 for c in value):
            raise ValueError('名称与提交身份不能为空或包含控制字符')
        return value

    @field_validator('repository')
    @classmethod
    def repository_url(cls, value: str) -> str:
        value = value.strip()
        if not value:
            return value
        if value.startswith('-') or any(c.isspace() for c in value):
            raise ValueError('仓库地址不能包含空白或命令选项')
        if '://' in value:
            parts = urlsplit(value)
            if parts.scheme not in ('https', 'ssh') or not parts.hostname or parts.password or parts.query or parts.fragment:
                raise ValueError('请使用不含密码或 Token 的 HTTPS/SSH 仓库地址')
            if parts.scheme == 'https' and parts.username:
                raise ValueError('HTTPS 仓库地址不能包含凭据')
        elif not (re.fullmatch(r'[\w.-]+@[\w.-]+:[\w./-]+', value) or
                  value.startswith('/') or re.match(r'^[A-Za-z]:[\\/]', value)):
            raise ValueError('请填写 HTTPS/SSH 仓库地址或本机绝对路径')
        return value

    @field_validator('base_branch')
    @classmethod
    def branch(cls, value: str) -> str:
        value = value.strip()
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_./-]{0,120}', value) or '..' in value or '//' in value or value.endswith(('/', '.', '.lock')):
            raise ValueError('分支名或前缀格式无效')
        return value

    @field_validator('allowed_paths')
    @classmethod
    def paths(cls, values: list[str]) -> list[str]:
        if not values:
            raise ValueError('至少配置一个可修改路径')
        for value in values:
            path = PurePosixPath(value)
            if not value or '\\' in value or path.is_absolute() or ':' in value or '..' in path.parts or '.git' in path.parts or value in ('.', '*', '**', '**/*'):
                raise ValueError('可修改路径必须是仓库内的明确相对路径，不能包含 .git 或 ..')
        return values

    @field_validator('test_commands')
    @classmethod
    def commands(cls, commands: list[list[str]]) -> list[list[str]]:
        for command in commands:
            if not command or len(command) > 50 or any(not arg or len(arg) > 1000 or '\x00' in arg or '\n' in arg or '\r' in arg for arg in command):
                raise ValueError('测试命令必须是非空参数数组，例如 ["python", "-m", "pytest"]')
        return commands

    @field_validator('services', 'business_rules')
    @classmethod
    def rules(cls, values: list[str]) -> list[str]:
        if any(not value.strip() or len(value) > 256 or '\x00' in value for value in values):
            raise ValueError('服务名和业务拒绝规则不能为空，且每项最多 256 字符')
        return [value.strip() for value in values]

    @model_validator(mode='after')
    def enabled_config(self):
        if self.enabled and (not self.repository or not self.test_commands):
            raise ValueError('启用自动修复前必须配置仓库和测试命令')
        return self

    def revision(self) -> str:
        return hashlib.sha256(json.dumps(self.model_dump(), sort_keys=True).encode()).hexdigest()
