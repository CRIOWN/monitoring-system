from __future__ import annotations

import json
import base64
import re
import time
import uuid
import ipaddress
from urllib.parse import quote, unquote, urlsplit, urlunsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from .secrets import SecretProtector
from .store import RepairStore


def canonical_repository(value: str) -> str:
    try:
        url = urlsplit(value.strip())
        if url.scheme != 'https' or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError()
        host = url.hostname.encode('idna').decode('ascii').lower()
        if ':' in host:
            host = '['+str(ipaddress.IPv6Address(host))+']'
        elif not re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?',host) or '..' in host:
            raise ValueError()
        port = url.port
        authority = host + (':'+str(port) if port and port != 443 else '')
        path = unquote(url.path).rstrip('/')
        if not path or '..' in path.split('/') or any(ord(c)<32 or c in '\\"\'`' for c in path):
            raise ValueError()
        return urlunsplit(('https',authority,quote(path,safe='/-._~'),'',''))
    except Exception as exc:
        raise ValueError('凭据必须绑定不含用户名、密码和查询参数的完整 HTTPS 仓库地址') from exc


class CredentialInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=1,max_length=100)
    username: str = Field(min_length=1,max_length=160)
    password: SecretStr = Field(repr=False)
    repository: str

    @field_validator('name','username')
    @classmethod
    def clean(cls,value,info):
        value = value.strip()
        if not value or any(ord(c)<32 for c in value):
            raise ValueError('名称和用户名不能为空或包含控制字符')
        if info.field_name == 'username' and not re.fullmatch(r'[\w.@+\\-]+',value):
            raise ValueError('用户名格式无效')
        return value

    @field_validator('password')
    @classmethod
    def password_value(cls,value):
        if not value.get_secret_value() or len(value.get_secret_value())>8192 or any(ord(c)<32 for c in value.get_secret_value()):
            raise ValueError('密码/访问令牌不能为空或包含控制字符，最多 8192 字符')
        return value

    @field_validator('repository')
    @classmethod
    def scope(cls,value):
        return canonical_repository(value)


class CredentialStore:
    def __init__(self,path=None,*,protector=None):
        self.db = RepairStore(path)
        self.protector = protector or SecretProtector()

    @staticmethod
    def _aad(row):
        return json.dumps([row['id'],row['username'],row['repository']],ensure_ascii=False,separators=(',',':')).encode('utf-8')

    @staticmethod
    def _public(row):
        return {key:row[key] for key in ('id','name','username','repository','created_at')} | {'configured':True}

    def create(self,body: CredentialInput):
        row = dict(id=uuid.uuid4().hex,name=body.name,username=body.username,repository=body.repository,created_at=time.time())
        encrypted = self.protector.encrypt(body.password.get_secret_value(),self._aad(row))
        with self.db.connect() as conn:
            conn.execute('INSERT INTO git_credentials VALUES (?,?,?,?,?,?)',
                         (row['id'],row['name'],row['username'],row['repository'],row['created_at'],encrypted))
        return self._public(row)

    def _row(self,identifier):
        with self.db.connect() as conn:
            row = conn.execute('SELECT * FROM git_credentials WHERE id=?',(identifier,)).fetchone()
        if row is None:
            raise ValueError('Git 凭据已删除或不存在，请重新选择')
        return row

    def metadata(self,identifier,repository=None):
        row = self._row(identifier)
        if repository is not None and canonical_repository(repository) != row['repository']:
            raise ValueError('所选 Git 凭据不适用于该仓库')
        return self._public(row)

    def list(self):
        with self.db.connect() as conn:
            rows = conn.execute('SELECT * FROM git_credentials ORDER BY created_at DESC').fetchall()
            projects = [json.loads(r[0]) for r in conn.execute('SELECT payload FROM repair_projects')]
        return [self._public(row) | {'projects':[p['project'] for p in projects if p.get('credential_id')==row['id']]} for row in rows]

    def password(self,identifier,repository):
        row = self._row(identifier)
        if canonical_repository(repository) != row['repository']:
            raise ValueError('所选 Git 凭据不适用于该仓库')
        return self.protector.decrypt(bytes(row['secret']),self._aad(row))

    def delete(self,identifier):
        with self.db.connect() as conn:
            result = conn.execute('DELETE FROM git_credentials WHERE id=?',(identifier,))
            if not result.rowcount:
                raise ValueError('Git 凭据已删除或不存在')

    def masker(self,identifier):
        # Keep only the encrypted snapshot for redaction if the credential is revoked mid-command.
        row = dict(self._row(identifier))
        def mask(text):
            try:
                value = self.protector.decrypt(bytes(row['secret']),self._aad(row))
            except ValueError:
                return '[内容已隐藏：无法安全解密所选凭据进行脱敏]'
            variants = {value,json.dumps(value,ensure_ascii=False)[1:-1],quote(value,safe=''),
                        base64.b64encode((row['username']+':'+value).encode()).decode()}
            for secret in sorted(variants,key=len,reverse=True):
                if secret:
                    text = text.replace(secret,'[redacted]')
            return text
        return mask
