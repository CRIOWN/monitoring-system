import sys
from pathlib import Path

import pytest
from log_agent.repair.agents import AgentProfile, AgentStore, resolve_snapshot
from log_agent.repair.store import RepairStore


def profile(**changes):
    return AgentProfile(name='test agent',kind='custom',program=sys.executable,args=['-c','print("ready")'],**changes)


def test_registry_default_and_project_selection(tmp_path):
    registry = AgentStore(str(tmp_path/'agents.db'))
    one = registry.save(profile())
    registry.set_default(one['id'])
    assert registry.snapshot('')['id'] == one['id']
    assert registry.snapshot(one['id'])['kind'] == 'custom'
    registry.delete(one['id'])
    with pytest.raises(ValueError):
        registry.snapshot('')


def test_profile_revision_guard(tmp_path):
    registry = AgentStore(str(tmp_path/'agents.db'))
    saved = registry.save(profile())
    snapshot = registry.snapshot(saved['id'])
    assert registry.validate_snapshot(snapshot)
    body = AgentProfile(**{**{key:saved[key] for key in AgentProfile.model_fields},'model':'other-model'})
    registry.save(body)
    with pytest.raises(ValueError):
        registry.validate_snapshot(snapshot)


def test_cannot_store_agent_keys_in_arguments():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        AgentProfile(name='bad',kind='cursor',program=sys.executable,args=['--api-key','test-secret'])


def test_deleted_profile_queues_review_instead_of_dropping_alert(tmp_path):
    from log_agent.repair.models import RepairProject
    store = RepairStore(str(tmp_path/'agents.db'))
    cfg = RepairProject(project='orders',agent_id='deleted')
    job = store.enqueue(cfg,'fp','error',{},'')
    assert job['status'] == 'needs_review'
    assert job['agent_snapshot']['id'] == 'deleted'


def test_in_place_cli_update_invalidates_verified_snapshot(tmp_path):
    program = tmp_path/'agent.py'
    program.write_text('version = 1')
    registry = AgentStore(str(tmp_path/'agents.db'))
    saved = registry.save(AgentProfile(name='stub',kind='custom',program=str(program)))
    registry.health(saved['id'],status='verified',version='1.0')
    snapshot = registry.snapshot(saved['id'])
    assert registry.validate_snapshot(snapshot,require_verified=True)
    program.write_text('version = 2')
    with pytest.raises(ValueError,match='程序文件已变化'):
        registry.validate_snapshot(snapshot,require_verified=True)


def test_push_transaction_rechecks_agent_disabled_during_remote_probe(tmp_path):
    from log_agent.repair.models import RepairProject
    registry = AgentStore(str(tmp_path/'agents.db'))
    saved = registry.save(profile())
    registry.health(saved['id'],status='verified')
    cfg = RepairProject(project='orders',enabled=True,repository='https://example.com/a.git',
                        test_commands=[['python','-m','pytest']],agent_id=saved['id'])
    registry.db.save_project(cfg)
    job = registry.db.enqueue(cfg,'fp','error',{},'')
    registry.db.claim()
    registry.save(AgentProfile(**{**{key:saved[key] for key in AgentProfile.model_fields},'enabled':False}))
    with pytest.raises(ValueError):
        registry.db.begin_push(job['id'],cfg.revision(),'a'*40,verify_agent=True)
    assert registry.db.get(job['id'])['status'] != 'pushing'


def test_builtin_permissions_cannot_be_overridden_by_arguments():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        AgentProfile(name='bad',kind='codex',program=sys.executable,args=['-c','sandbox_mode="danger-full-access"'])


def test_wrapper_with_unchanged_path_cannot_hide_cli_version_update(tmp_path,monkeypatch):
    registry = AgentStore(str(tmp_path/'agents.db'))
    saved = registry.save(AgentProfile(name='wrapper',kind='codex',program=sys.executable))
    registry.health(saved['id'],status='verified',version='1.0')
    snapshot = registry.snapshot(saved['id'])
    monkeypatch.setattr('log_agent.repair.agents.probe_version',lambda profile:'2.0',raising=False)
    with pytest.raises(ValueError,match='版本已变化'):
        registry.validate_snapshot(snapshot,require_verified=True)
