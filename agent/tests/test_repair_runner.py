import os
import sys

import pytest
from log_agent.repair.runner import Runner, RepairError, redact


@pytest.mark.skipif(os.name != 'nt', reason='Windows command resolution')
def test_windows_path_resolves_cmd_wrappers(tmp_path, monkeypatch):
    command = tmp_path/'repair-test.cmd'
    command.write_text('@echo off\necho resolved\n')
    monkeypatch.setenv('PATH', str(tmp_path)+os.pathsep+os.environ['PATH'])
    assert 'resolved' in Runner().run(['repair-test']).stdout


def test_command_timeout_and_redaction():
    with pytest.raises(RepairError, match='超时'):
        Runner(timeout=0.1).run([sys.executable,'-c','import time; time.sleep(2)'])
    text = redact('https://private-token@example.com/a api_key=private-key-value ghp_123456789012345678901234')
    assert 'private-token' not in text and 'private-key-value' not in text and 'ghp_' not in text
    assert 'actual-bearer-value' not in redact('Authorization: Bearer actual-bearer-value')
    assert 'actual-basic-value' not in redact('Authorization: Basic actual-basic-value')
