import concurrent.futures

import pytest
from pydantic import ValidationError
from log_agent.repair.models import RepairProject
from log_agent.repair.store import RepairStore


def config(project='orders', **extra):
    return RepairProject(project=project, repository='https://example.com/team/orders.git',
                         test_commands=[['python', '-m', 'pytest']], **extra)


def test_each_project_has_its_own_base_branch(tmp_path):
    store = RepairStore(str(tmp_path/'jobs.db'))
    store.save_project(config(base_branch='develop'))
    store.save_project(config('billing', base_branch='release/2.0'))
    assert store.get_project('orders').base_branch == 'develop'
    assert store.get_project('billing').base_branch == 'release/2.0'
    assert not store.get_project('orders').enabled


@pytest.mark.parametrize('extra', [dict(base_branch='--upload-pack=evil'), dict(base_branch='main..x'),
                                  dict(repository='https://token@example.com/a.git'),
                                  dict(allowed_paths=['../outside']), dict(allowed_paths=['.git/']),
                                  dict(enabled=True, test_commands=[])])
def test_reject_invalid_config(extra):
    data = config().model_dump()
    data.update(extra)
    with pytest.raises(ValidationError):
        RepairProject(**data)


def test_dedupe_atomic_claim_and_expired_lease(tmp_path):
    store = RepairStore(str(tmp_path/'jobs.db'))
    cfg = config(enabled=True)
    store.save_project(cfg)
    one = store.enqueue(cfg, 'fp', 'failure', {'summary':'failure'}, 'orders-api')
    two = store.enqueue(cfg, 'fp', 'failure', {'summary':'failure'}, 'orders-api')
    assert one['id'] == two['id']
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        claimed = list(pool.map(lambda _: store.claim(lease_seconds=10), range(2)))
    assert sum(item is not None for item in claimed) == 1
    store.recover_expired(now=10**12)
    assert store.get(one['id'])['status'] == 'needs_review'


def test_cancel_and_retry_are_explicit(tmp_path):
    store = RepairStore(str(tmp_path/'jobs.db'))
    cfg = config(enabled=True)
    store.save_project(cfg)
    job = store.enqueue(cfg, 'fp', 'failure', {}, '')
    store.cancel(job['id'])
    assert store.claim() is None
    retry = store.retry(job['id'])
    assert retry['id'] != job['id']
    assert retry['parent_id'] == job['id']
    assert retry['status'] == 'queued'


def test_recheck_does_not_hide_newer_generation(tmp_path):
    store = RepairStore(str(tmp_path/'jobs.db'))
    cfg = config(enabled=True)
    store.save_project(cfg)
    old = store.enqueue(cfg, 'fp', 'failure', {}, '')
    store.update(old['id'], status='pushed')
    new = store.enqueue(cfg, 'fp', 'failure', {}, '', parent_id=old['id'], expected_base_sha='a'*40)
    store.update(new['id'], status='testing')
    store.enqueue(cfg, 'fp', 'failure', {}, '')
    assert store.list_tasks('orders', 'fp', 1)[0]['id'] == new['id']


def test_unknown_push_cannot_be_cancelled_to_bypass_confirmation(tmp_path):
    store = RepairStore(str(tmp_path/'jobs.db'))
    cfg = config(enabled=True)
    store.save_project(cfg)
    job = store.enqueue(cfg, 'fp', 'failure', {}, '')
    store.update(job['id'], status='needs_review', commit_sha='a'*40, branch='codex/fix-a')
    with pytest.raises(ValueError, match='远端'):
        store.cancel(job['id'])
