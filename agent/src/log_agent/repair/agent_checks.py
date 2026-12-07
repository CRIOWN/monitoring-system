import re
import time
import uuid
from pathlib import Path

from .agents import AgentStore, program_signature, probe_version
from .executors import LocalExecutor, program_argv
from .runner import Runner, execution_env, redact


def check_agent(store: AgentStore,identifier: str):
    profile = store.get(identifier)
    try:
        signature = program_signature(profile)
        runner = Runner(timeout=20)
        executable = program_argv(profile['program'],profile['kind'])
        version = probe_version(profile)
        help_text = runner.run(executable+['--help'],env=execution_env(coding=True)).stdout
        required = {'codex':['exec'], 'cursor':['--print','--sandbox','--workspace','--trust','--auto-review'],
                    'zcode':['--prompt','--cwd','--mode'], 'claude':['--print','--allowedTools'],
                    'opencode':['run','--standalone'], 'custom':[]}[profile['kind']]
        if any(flag not in help_text for flag in required):
            raise ValueError('本机 CLI 版本缺少所需的非交互/权限参数，请升级或检查程序类型')
        if profile['kind'] != 'custom' and version == 'unknown':
            raise ValueError('无法识别本机 CLI 版本，请检查程序入口')
        return store.health(identifier,expected_revision=profile['revision'],status='version_ok',
                            version=version,program_signature=signature,last_error='版本检查通过；还需隔离试跑验证登录和写入能力')
    except Exception as exc:
        return store.health(identifier,expected_revision=profile['revision'],status='needs_setup',last_error=redact(str(exc)))


def smoke_agent(store: AgentStore,identifier: str):
    profile = store.get(identifier)
    workspace = Path(store.db.path).resolve().parent/'agent-checks'/uuid.uuid4().hex
    workspace.mkdir(parents=True,mode=0o700)
    (workspace/'src').mkdir()
    runner = Runner(timeout=120)
    try:
        if not profile.get('version'):
            raise ValueError('请先检测程序版本，再执行隔离试跑')
        store.validate_snapshot(profile)
        signature = program_signature(profile)
        runner.run(['git','init','-q'],cwd=workspace)
        output = LocalExecutor(profile).execute(workspace,
            'This is generated sample data for an agent capability check. Create only src/agent-probe.txt '
            'containing exactly agent-ready. Do not access other directories, Git credentials, MCP, browser, '
            'or network tools. Do not start services or modify Git metadata. No confirmation is required.',runner)
        target = workspace/'src/agent-probe.txt'
        if target.is_symlink() or not target.is_file() or target.read_text(encoding='utf-8').strip() != 'agent-ready':
            raise ValueError('Agent 未完成受控文件写入；请检查登录、权限或 CLI 版本。'+redact(output))
        changed = runner.run(['git','status','--porcelain=v1','-z','--untracked-files=all'],cwd=workspace).stdout
        files = [entry[3:] for entry in changed.split('\x00') if entry]
        if files != ['src/agent-probe.txt']:
            raise ValueError('隔离试跑产生了额外修改，暂不能作为自动修复执行器')
        return store.health(identifier,expected_revision=profile['revision'],status='verified',program_signature=signature,last_error='隔离文件写入已验证',smoke_at=time.time())
    except Exception as exc:
        return store.health(identifier,expected_revision=profile['revision'],status='needs_setup',last_error=redact(str(exc)))
