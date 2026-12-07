import json
import subprocess
import sys

import pytest
from log_agent.repair.executors import LocalExecutor, parse_output
from log_agent.repair.models import RepairProject


@pytest.mark.parametrize('kind,flag',[('codex','exec'),('cursor','--print'),('zcode','--prompt'),('claude','-p'),('opencode','run')])
def test_each_agent_uses_its_own_protocol_and_no_business_logs_in_args(tmp_path,kind,flag):
    class FakeRunner:
        def run(self,args,**kwargs):
            self.args,self.env = args,kwargs['env']
            prompt_files = list(tmp_path.glob('._monitoring_*/instructions.md'))
            assert len(prompt_files) == 1
            assert 'private-generated-evidence' in prompt_files[0].read_text(encoding='utf-8')
            return subprocess.CompletedProcess(args,0,json.dumps({'type':'result','result':'done','response':'done'})+'\n')
    runner = FakeRunner()
    snapshot = dict(id='test',name='agent',kind=kind,program=sys.executable,model='',args=[],enabled=True)
    output = LocalExecutor(snapshot).run(tmp_path,{'report':{'summary':'private-generated-evidence'}},RepairProject(project='p'),runner)
    assert flag in runner.args
    if kind == 'cursor':
        assert '--trust' in runner.args
        assert runner.args[runner.args.index('--sandbox')+1] == 'enabled'
        assert not set(runner.args) & {'--force','--yolo','-f','--approve-mcps'}
    leaked = 'private-generated-evidence' in str(runner.args)
    assert not leaked
    assert not list(tmp_path.glob('._monitoring_*'))
    assert 'done' in output


def test_protocol_error_is_not_success():
    from log_agent.repair.runner import RepairError
    with pytest.raises(RepairError):
        parse_output('cursor','{"type":"result","is_error":true,"result":"Login required"}')
