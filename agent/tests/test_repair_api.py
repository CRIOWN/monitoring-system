import json

from fastapi.testclient import TestClient
from llm_client import ChatResult
from log_agent.alerts import AlertSettings
from log_agent.api.app import create_app
from log_agent.repair.store import RepairStore
from log_query import LogLine, LogQueryResult


class Logs:
    def query(self, request):
        return LogQueryResult(lines=[LogLine(timestamp='t', message='ERROR NullPointerException', service='orders-api')])


class Model:
    def chat(self, *args, **kwargs):
        return ChatResult(content=json.dumps(dict(summary='NPE', suspected_cause='null', evidence=['ERROR NullPointerException'],
            recommendations=['fix'], confidence='high', classification='defect', classification_reason='code defect', repair_recommended=True)), model='test')


def client():
    return TestClient(create_app(log_query_port=Logs(), llm_client=Model(), alert_settings=AlertSettings(cooldown_seconds=0)))


def project(**extra):
    return dict(project='orders', enabled=True, repository='https://example.com/orders.git', base_branch='develop',
                test_commands=[['python','-m','pytest']], **extra)


def webhook():
    return dict(status='firing', alerts=[dict(status='firing', fingerprint='fp-orders',
        labels=dict(project='orders',service='orders-api',alertname='NPE'))])


def test_project_settings_and_empty_queue():
    api = client()
    assert api.get('/api/settings/repairs').json()['items'] == []
    saved = api.put('/api/settings/repairs', json=project())
    assert saved.status_code == 200
    assert saved.json()['base_branch'] == 'develop'
    assert api.get('/api/repairs').json()['items'] == []


def test_webhook_enqueues_only_once_and_exposes_status():
    api = client()
    api.put('/api/settings/repairs', json=project())
    for _ in range(2):
        response = api.post('/api/alerts/grafana', json=webhook())
        assert response.status_code == 200
    tasks = api.get('/api/repairs', params={'project':'orders'}).json()['items']
    assert len(tasks) == 1
    assert tasks[0]['status'] == 'queued'
    assert 'config' not in tasks[0]
    detail = api.get('/api/alerts/fp-orders').json()
    assert detail['repair_task']['id'] == tasks[0]['id']
    assert api.post('/api/repairs/'+tasks[0]['id']+'/cancel').status_code == 200
    assert api.post('/api/repairs/'+tasks[0]['id']+'/retry').status_code == 200


def test_business_rule_overrides_auto_repair():
    api = client()
    api.put('/api/settings/repairs', json=project(business_rules=['NullPointerException']))
    response = api.post('/api/alerts/grafana', json=webhook()).json()
    assert response['results'][0]['report']['classification'] == 'business'
    assert api.get('/api/repairs').json()['items'] == []


def test_unmapped_service_is_not_automatically_repaired():
    api = client()
    api.put('/api/settings/repairs', json=project(services=['billing-api']))
    api.post('/api/alerts/grafana', json=webhook())
    assert api.get('/api/repairs').json()['items'] == []


def test_bad_credentials_rejected_and_missing_job_404():
    api = client()
    cfg = project()
    cfg['repository']='https://secret@example.com/a.git'
    assert api.put('/api/settings/repairs', json=cfg).status_code == 422
    assert api.get('/api/repairs/missing').status_code == 404


def test_alert_and_task_transaction_rolls_back_together(monkeypatch):
    api = client()
    api.put('/api/settings/repairs', json=project())
    def broken(*args, **kwargs):
        raise RuntimeError('simulate queue storage error')
    monkeypatch.setattr(RepairStore, 'enqueue', broken)
    api.post('/api/alerts/grafana', json=webhook())
    assert api.get('/api/alerts/fp-orders').status_code == 404


def test_reanalyze_and_queue_status_are_available():
    api = client()
    api.put('/api/settings/repairs', json=project())
    api.post('/api/alerts/grafana', json=webhook())
    response = api.post('/api/alerts/fp-orders/reanalyze')
    assert response.status_code == 200
    assert response.json()['results'][0]['report']['classification'] == 'defect'
    assert api.get('/api/repairs').json()['worker']['online'] is False
