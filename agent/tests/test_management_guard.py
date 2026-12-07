from fastapi import FastAPI
from fastapi.testclient import TestClient
from log_agent.api.management import ManagementGuard


def client(peer='127.0.0.1',base='http://127.0.0.1'):
    app = FastAPI()
    app.add_middleware(ManagementGuard)
    @app.get('/api/settings/example')
    def settings():
        return {'ok':True}
    return TestClient(app,client=(peer,40000),base_url=base)


def test_local_management_rejects_cross_origin_and_spoofed_host():
    assert client().get('/api/settings/example').status_code == 200
    assert client().get('/api/settings/example',headers={'Origin':'https://evil.example'}).status_code == 403
    assert client(base='http://evil.example').get('/api/settings/example').status_code == 403


def test_remote_management_requires_token_and_https(monkeypatch):
    remote = client('203.0.113.8','https://console.example.com')
    assert remote.get('/api/settings/example').status_code == 403
    monkeypatch.setenv('MANAGEMENT_TOKEN','test-management-token')
    assert remote.get('/api/settings/example').status_code == 401
    assert remote.get('/api/settings/example',headers={'X-Management-Token':'test-management-token'}).status_code == 200
    assert client('203.0.113.8','http://console.example.com').get('/api/settings/example',headers={'X-Management-Token':'test-management-token'}).status_code == 403


def test_configured_token_also_protects_local_calls(monkeypatch):
    monkeypatch.setenv('MANAGEMENT_TOKEN','test-management-token')
    assert client().get('/api/settings/example').status_code == 401
