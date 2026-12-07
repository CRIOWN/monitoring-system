import base64
import os
import subprocess
import sys

import pytest
from log_agent.repair.credentials import CredentialStore, CredentialInput
from log_agent.repair.git_auth import GitAuth
from log_agent.repair.secrets import SecretProtector
from log_agent.repair.runner import execution_env


def test_only_git_gets_short_lived_auth_channel(tmp_path,monkeypatch):
    monkeypatch.setenv('GIT_CREDENTIAL_MASTER_KEY',base64.b64encode(b'k'*32).decode())
    store = CredentialStore(str(tmp_path/'auth.db'),protector=SecretProtector('aesgcm'))
    saved = store.create(CredentialInput(name='test',username='test-user',password='test-only-secret',repository='https://example.com/team/repo.git'))
    auth = GitAuth(store)
    with auth.environment(saved['id'],saved['repository']) as env:
        assert 'test-only-secret' not in str(env)
        helper = os.path.join(os.path.dirname(__file__),'../src/log_agent/repair/git_askpass.py')
        result = subprocess.run([sys.executable,helper,"Password for 'https://example.com/team/repo.git':"],env=env,capture_output=True,text=True)
        assert result.returncode == 0
        matched = result.stdout.strip() == 'test-only-secret'
        assert matched
        git_result = subprocess.run(['git','credential','fill'],input='protocol=https\nhost=example.com\npath=team/repo.git\n\n',
                                    env=env,capture_output=True,text=True)
        assert git_result.returncode == 0
        matched = 'username=test-user' in git_result.stdout and 'password=test-only-secret' in git_result.stdout
        assert matched
        for path in (tmp_path).rglob('*'):
            if path.is_file():
                assert b'test-only-secret' not in path.read_bytes()
        assert not any(key.startswith('MONITORING_GIT_AUTH_') for key in execution_env(coding=True))
        store.delete(saved['id'])
        denied = subprocess.run([sys.executable,helper,"Password for 'https://example.com/team/repo.git':"],env=env,capture_output=True,text=True)
        assert denied.returncode != 0
    expired = subprocess.run([sys.executable,helper,"Password for 'https://example.com/team/repo.git':"],env=env,capture_output=True,text=True)
    assert expired.returncode != 0
