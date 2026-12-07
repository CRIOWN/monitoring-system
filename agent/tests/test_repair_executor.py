import subprocess

from log_agent.repair.models import RepairProject
from log_agent.repair.worker import CodexExecutor


def test_coding_process_does_not_inherit_desktop_session_or_credentials(monkeypatch, tmp_path):
    monkeypatch.setenv('CODEX_THREAD_ID','parent-thread')
    monkeypatch.setenv('CODEX_APP_TOOLS_PIPE_PATH','parent-private-pipe')
    monkeypatch.setenv('CODEX_HOME',str(tmp_path/'auth-home'))
    monkeypatch.setenv('GITHUB_TOKEN','test-token')
    monkeypatch.setattr('log_agent.repair.worker.shutil.which', lambda name: '/fake/codex.exe')
    class Runner:
        def run(self, args, **kwargs):
            self.env = kwargs['env']
            return subprocess.CompletedProcess(args,0,'{"type":"item.completed","item":{"type":"agent_message","text":"done"}}\n')
    runner = Runner()
    output = CodexExecutor().run(tmp_path, {'report':{'summary':'generated test'}}, RepairProject(project='test'), runner)
    assert output == 'done'
    inherited_session = 'CODEX_THREAD_ID' in runner.env or 'CODEX_APP_TOOLS_PIPE_PATH' in runner.env
    inherited_secret = 'GITHUB_TOKEN' in runner.env
    assert not inherited_session
    assert not inherited_secret
    assert runner.env['CODEX_HOME'] == str(tmp_path/'auth-home')
