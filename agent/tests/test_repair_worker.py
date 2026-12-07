import subprocess
import sys
from pathlib import Path

import pytest
from log_agent.repair.models import RepairProject
from log_agent.repair.store import RepairStore
from log_agent.repair.worker import RepairWorker


def git(folder, *args):
    return subprocess.check_output(['git', '-c', 'commit.gpgsign=false', *args], cwd=folder, text=True).strip()


@pytest.fixture
def setup(tmp_path):
    source = tmp_path/'source'
    source.mkdir()
    git(source, 'init', '-b', 'develop')
    git(source, 'config', 'user.name', 'Test Bot')
    git(source, 'config', 'user.email', 'test@example.com')
    (source/'src').mkdir()
    (source/'src/value.py').write_text('value = None\n')
    git(source, 'add', '.')
    git(source, 'commit', '-m', 'baseline')
    remote = tmp_path/'remote.git'
    cloned = subprocess.run(['git','clone','--bare',str(source),str(remote)], capture_output=True, text=True)
    assert cloned.returncode == 0, cloned.stderr
    store = RepairStore(str(tmp_path/'jobs.db'))
    cfg = RepairProject(project='orders', enabled=True, repository=str(remote), base_branch='develop',
                        test_commands=[[sys.executable,'-c',"assert 'value = 1' in open('src/value.py').read()"]])
    store.save_project(cfg)
    job = store.enqueue(cfg, 'fp', 'NPE', dict(classification='defect', confidence='high',
                        evidence=['ERROR NullPointerException'], summary='NPE', repair_recommended=True), '')
    return store, cfg, job, remote, tmp_path


class Editor:
    def run(self, repo, job, config, runner):
        (repo/'src/value.py').write_text('value = 1\n')
        (repo/'tests').mkdir(exist_ok=True)
        (repo/'tests/test_value.py').write_text("assert 'value = 1' in open('src/value.py').read()\n")


def worker(setup, editor=None):
    store, cfg, job, remote, tmp = setup
    return RepairWorker(store, workspace=tmp/'work', executor=editor or Editor())


def test_success_pushes_new_branch_and_keeps_baseline(setup):
    store, cfg, job, remote, tmp = setup
    baseline = git(remote, 'rev-parse', 'develop')
    assert worker(setup).run_once()
    result = store.get(job['id'])
    assert result['status'] == 'pushed', result['error']
    assert result['branch'].startswith('bugfix/')
    assert git(remote, 'rev-parse', result['branch']) == result['commit_sha']
    assert git(remote, 'rev-parse', 'develop') == baseline
    assert result['test_results'][0]['exit_code'] == 0
    assert not worker(setup).run_once()


def test_test_failure_never_pushes(setup):
    class NoFix(Editor):
        def run(self, repo, *args):
            super().run(repo, *args)
            (repo/'src/value.py').write_text('value = 2\n')
    worker(setup, NoFix()).run_once()
    store, cfg, job, remote, tmp = setup
    assert store.get(job['id'])['status'] == 'failed'
    assert not git(remote, 'branch', '--list', 'bugfix/*')


@pytest.mark.parametrize('bad_path', ['private.env', 'src/.env', 'src/secret.key', 'README.md'])
def test_scope_and_sensitive_files_block_push(setup, bad_path):
    class BadEditor(Editor):
        def run(self, repo, *args):
            super().run(repo, *args)
            (repo/bad_path).write_text('private data')
    worker(setup, BadEditor()).run_once()
    store, cfg, job, remote, tmp = setup
    assert store.get(job['id'])['status'] == 'failed'
    assert not git(remote, 'branch', '--list', 'bugfix/*')


def test_agent_cannot_redirect_remote(setup):
    class BadEditor(Editor):
        def run(self, repo, *args):
            super().run(repo, *args)
            git(repo, 'remote', 'set-url', 'origin', 'https://example.com/other.git')
    worker(setup, BadEditor()).run_once()
    store, _, job, remote, _ = setup
    assert store.get(job['id'])['status'] == 'failed'
    assert not git(remote, 'branch', '--list', 'bugfix/*')


def test_cancel_during_execution_blocks_push(setup):
    class CancelEditor(Editor):
        def run(self, repo, job, config, runner):
            super().run(repo, job, config, runner)
            setup[0].cancel(job['id'])
    worker(setup, CancelEditor()).run_once()
    assert setup[0].get(setup[2]['id'])['status'] == 'cancelled'
    assert not git(setup[3], 'branch', '--list', 'bugfix/*')


def test_changed_configuration_stops_queued_job(setup):
    store, config, job, remote, _ = setup
    store.save_project(config.model_copy(update={'base_branch':'main'}))
    worker(setup).run_once()
    assert store.get(job['id'])['status'] == 'needs_review'
    assert not git(remote, 'branch', '--list', 'bugfix/*')


def test_repeat_rechecks_baseline_without_duplicate_push(setup):
    store, cfg, job, remote, tmp = setup
    engine = worker(setup)
    engine.run_once()
    assert store.get(job['id'])['status'] == 'pushed'
    store.enqueue(cfg, 'fp', 'NPE', job['report'], '')
    assert engine.run_once()  # check the baseline; no additional coding job
    assert len(store.list_tasks()) == 1
    source = tmp/'source'
    (source/'src/version.py').write_text('version = 2\n')
    git(source, 'add', '.')
    git(source, 'commit', '-m', 'new baseline')
    git(source, 'push', str(remote), 'develop')
    current_report = dict(job['report'], summary='fresh evidence after baseline update')
    store.enqueue(cfg, 'fp', 'NPE', current_report, '')
    assert engine.run_once()
    assert len(store.list_tasks()) == 2
    assert engine.run_once()
    latest = next(t for t in store.list_tasks() if t['id'] != job['id'])
    assert latest['status'] == 'pushed', latest['error']
    assert latest['base_sha'] != store.get(job['id'])['base_sha']
    assert latest['report']['summary'] == current_report['summary']


def test_missing_regression_test_blocks_push(setup):
    class NoRegression(Editor):
        def run(self, repo, *args):
            (repo/'src/value.py').write_text('value = 1\n')
    worker(setup, NoRegression()).run_once()
    assert setup[0].get(setup[2]['id'])['status'] == 'failed'
    assert not git(setup[3], 'branch', '--list', 'bugfix/*')


def test_agent_index_flags_cannot_smuggle_untested_content(setup):
    class IndexEditor(Editor):
        def run(self, repo, *args):
            super().run(repo, *args)
            (repo/'src/value.py').write_text('value = 999\n')
            git(repo, 'add', 'src/value.py')
            git(repo, 'update-index', '--assume-unchanged', 'src/value.py')
            (repo/'src/value.py').write_text('value = 1\n')
    worker(setup, IndexEditor()).run_once()
    result = setup[0].get(setup[2]['id'])
    assert result['status'] == 'pushed', result['error']
    assert git(setup[3], 'show', result['branch']+':src/value.py') == 'value = 1'


def test_unknown_push_is_reconciled_before_retry(setup):
    from log_agent.repair.service import RepairService
    store, cfg, job, remote, tmp = setup
    worker(setup).run_once()
    pushed = store.get(job['id'])
    store.update(job['id'], status='needs_review', error='confirmation interrupted')
    with pytest.raises(ValueError, match='远端'):
        store.retry(job['id'])
    recovered = RepairService(store).retry(job['id'])
    assert recovered['status'] == 'pushed'
    assert recovered['commit_sha'] == pushed['commit_sha']
    assert len(store.list_tasks()) == 1


def test_existing_bugfix_branch_is_never_updated(setup,monkeypatch):
    import log_agent.repair.worker as module
    monkeypatch.setattr(module,'repair_branch',lambda identifier:'bugfix/fixed-test')
    store,cfg,job,remote,tmp = setup
    base = git(remote,'rev-parse','develop')
    git(remote,'update-ref','refs/heads/bugfix/fixed-test',base)
    worker(setup).run_once()
    assert store.get(job['id'])['status'] == 'failed'
    assert git(remote,'rev-parse','bugfix/fixed-test') == base


def test_create_only_lease_rejects_racing_branch(setup,monkeypatch):
    import log_agent.repair.worker as module
    store,cfg,job,remote,tmp = setup
    monkeypatch.setattr(module,'repair_branch',lambda identifier:'bugfix/racing-test')
    original = module.run_git_network
    base = git(remote,'rev-parse','develop')
    def racing(runner,args,config,**kwargs):
        if 'push' in args:
            git(remote,'update-ref','refs/heads/bugfix/racing-test',base)
        return original(runner,args,config,**kwargs)
    monkeypatch.setattr(module,'run_git_network',racing)
    worker(setup).run_once()
    assert store.get(job['id'])['status'] == 'needs_review'
    assert git(remote,'rev-parse','bugfix/racing-test') == base
