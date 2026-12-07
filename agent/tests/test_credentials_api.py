from fastapi.testclient import TestClient
from log_agent.api.app import create_app


def test_credentials_create_only_no_echo_and_delete(monkeypatch):
    from log_agent.repair.credentials import CredentialStore
    from log_agent.repair.secrets import SecretProtector
    import base64
    monkeypatch.setenv('GIT_CREDENTIAL_MASTER_KEY',base64.b64encode(b'k'*32).decode())
    monkeypatch.setattr('log_agent.repair.management_api.CredentialStore',lambda:CredentialStore(protector=SecretProtector('aesgcm')))
    client = TestClient(create_app())
    body = dict(name='private',username='user',password='test-only-password',repository='https://example.com/a.git')
    response = client.post('/api/settings/git-credentials',json=body)
    assert response.status_code == 201
    identifier = response.json()['id']
    leaked = 'test-only-password' in response.text or 'secret' in response.json()
    assert not leaked
    listing = client.get('/api/settings/git-credentials')
    leaked = 'test-only-password' in listing.text or 'ciphertext' in listing.text
    assert not leaked
    for method in ('put','patch'):
        assert getattr(client,method)('/api/settings/git-credentials/'+identifier,json=body).status_code == 405
    assert client.delete('/api/settings/git-credentials/'+identifier).status_code == 204
    assert not client.get('/api/settings/git-credentials').json()['items']


def test_invalid_secret_not_reflected_in_validation_error():
    client = TestClient(create_app())
    response = client.post('/api/settings/git-credentials',json={'username':'user','password':'test-private-secret'})
    assert response.status_code == 422
    reflected = 'test-private-secret' in response.text
    assert not reflected
