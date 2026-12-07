import base64
import os
import sqlite3

import pytest
from log_agent.repair.credentials import CredentialStore, CredentialInput, canonical_repository
from log_agent.repair.secrets import SecretProtector


@pytest.fixture
def vault(tmp_path, monkeypatch):
    monkeypatch.setenv('GIT_CREDENTIAL_MASTER_KEY',base64.b64encode(b'k'*32).decode())
    return CredentialStore(str(tmp_path/'vault.db'), protector=SecretProtector(mode='aesgcm'))


def create(vault):
    return vault.create(CredentialInput(name='private repo',username='test-user',password='test-only-private-value',
                                       repository='https://example.com/team/private.git'))


def test_encrypted_immutable_metadata_and_delete(vault):
    metadata = create(vault)
    assert 'password' not in metadata and 'ciphertext' not in metadata
    assert vault.password(metadata['id'],'https://example.com/team/private.git') == 'test-only-private-value'
    assert b'test-only-private-value' not in open(vault.db.path,'rb').read()
    assert vault.list()[0]['username'] == 'test-user'
    vault.delete(metadata['id'])
    with pytest.raises(ValueError):
        vault.password(metadata['id'],'https://example.com/team/private.git')


def test_exact_repository_scope_and_metadata_binding(vault):
    saved = create(vault)
    for target in ['https://evil.example/team/private.git','https://example.com/team/other.git','http://example.com/team/private.git']:
        with pytest.raises(ValueError):
            vault.password(saved['id'],target)
    with vault.db.connect() as conn:
        conn.execute('UPDATE git_credentials SET username=? WHERE id=?',('tampered',saved['id']))
    with pytest.raises(ValueError):
        vault.password(saved['id'],'https://example.com/team/private.git')


def test_missing_or_wrong_master_key_fails_closed(vault, monkeypatch):
    saved = create(vault)
    monkeypatch.setenv('GIT_CREDENTIAL_MASTER_KEY',base64.b64encode(b'x'*32).decode())
    with pytest.raises(ValueError):
        vault.password(saved['id'],'https://example.com/team/private.git')
    monkeypatch.delenv('GIT_CREDENTIAL_MASTER_KEY')
    with pytest.raises(ValueError):
        create(vault)


@pytest.mark.parametrize('url',['https://bad&host/a.git','https://bad%22host/a.git','https://a..example/a.git'])
def test_repository_cannot_inject_askpass_prompt(url):
    with pytest.raises(ValueError):
        canonical_repository(url)


def test_password_cannot_inject_git_credential_protocol():
    with pytest.raises(ValueError):
        CredentialInput(name='bad',username='user',password='test-password\nusername=other',repository='https://example.com/a.git')


@pytest.mark.skipif(os.name != 'nt',reason='Windows DPAPI')
def test_native_dpapi_round_trip():
    protector = SecretProtector()
    encrypted = protector.encrypt('test-dpapi-value',b'bound-metadata')
    assert b'test-dpapi-value' not in encrypted
    assert protector.decrypt(encrypted,b'bound-metadata') == 'test-dpapi-value'
    with pytest.raises(ValueError):
        protector.decrypt(encrypted,b'wrong-metadata')
