import sys

from fastapi.testclient import TestClient
from log_agent.api.app import create_app
from log_agent.repair.agents import AgentStore


def test_agent_api_does_not_trust_client_health_and_default_requires_verification():
    client = TestClient(create_app())
    body = dict(name='test tool',kind='custom',program=sys.executable,args=[])
    assert client.post('/api/settings/local-agents',json=body | {'status':'verified'}).status_code == 422
    result = client.post('/api/settings/local-agents',json=body)
    assert result.status_code == 200
    agent = result.json()
    assert agent['status'] == 'unchecked'
    assert client.post('/api/settings/local-agents/'+agent['id']+'/default').status_code == 409
    AgentStore().health(agent['id'],status='verified',version='1.0')
    assert client.post('/api/settings/local-agents/'+agent['id']+'/default').status_code == 200
    assert client.get('/api/settings/local-agents').json()['default_id'] == agent['id']
    assert client.delete('/api/settings/local-agents/'+agent['id']).status_code == 204
    cfg = dict(project='orders',enabled=True,repository='https://example.com/a.git',test_commands=[['python','-m','pytest']])
    assert client.put('/api/settings/repairs',json=cfg).status_code == 400
