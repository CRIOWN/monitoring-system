"""Bounded subprocess execution. No shell and no model-controlled command templates."""
from __future__ import annotations

import os
import re
import signal
import shutil
import subprocess
import tempfile
import time
from pathlib import Path


class RepairError(Exception):
    pass


class Cancelled(RepairError):
    pass


def execution_env(*, coding=False):
    allowed = {'PATH','PATHEXT','SYSTEMROOT','WINDIR','COMSPEC','TEMP','TMP','HOME','USERPROFILE',
               'APPDATA','LOCALAPPDATA','PROGRAMFILES','PROGRAMFILES(X86)','PROGRAMW6432','OS',
               'NUMBER_OF_PROCESSORS','PROCESSOR_ARCHITECTURE','LANG','LC_ALL','JAVA_HOME','MAVEN_HOME',
               'M2_HOME','GRADLE_USER_HOME','NVM_HOME','NVM_SYMLINK','PNPM_HOME',
               'SSL_CERT_FILE','SSL_CERT_DIR','NODE_EXTRA_CA_CERTS','HTTP_PROXY','HTTPS_PROXY','NO_PROXY'}
    if coding:
        allowed.add('CODEX_HOME')
    env = {key:value for key,value in os.environ.items() if key.upper() in allowed}
    env.update(PYTHONUTF8='1', PYTHONUNBUFFERED='1', PYTHONDONTWRITEBYTECODE='1', GIT_TERMINAL_PROMPT='0', GCM_INTERACTIVE='Never',
               GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='credential.helper', GIT_CONFIG_VALUE_0='')
    return env


def redact(text: str,*,limit=4000) -> str:
    text = re.sub(r'(https?://)[^/\s@]+@', r'\1[redacted]@', text)
    text = re.sub(r'(?:github_pat_[\w]+|gh[pousr]_[\w]+|sk-[\w-]{16,})', '[redacted]', text)
    text = re.sub(r'(?i)(authorization\s*[:=]\s*)(?:bearer|basic)\s+[^\s,;]+', r'\1[redacted]', text)
    text = re.sub(r'(?i)((?:password|api[_-]?key|access[_-]?token|authorization)\s*[:=]\s*)[^\s,;]+', r'\1[redacted]', text)
    return text[-limit:] if limit else text


class Runner:
    def __init__(self, *, timeout=900, cancelled=lambda: False):
        self.deadline = time.monotonic() + timeout
        self.cancelled = cancelled
        self.git_index = None
        self.masker = lambda value:value

    def clean(self,text,*,limit=4000):
        return redact(self.masker(str(text)),limit=limit)

    def git_env(self):
        env = dict(os.environ, GIT_TERMINAL_PROMPT='0', GCM_INTERACTIVE='Never', GIT_NO_REPLACE_OBJECTS='1')
        for key in ('GIT_DIR','GIT_WORK_TREE','GIT_COMMON_DIR','GIT_INDEX_FILE','GIT_OBJECT_DIRECTORY','GIT_ALTERNATE_OBJECT_DIRECTORIES'):
            env.pop(key, None)
        if self.git_index:
            env['GIT_INDEX_FILE'] = str(self.git_index)
        return env

    def check(self):
        if self.cancelled():
            raise Cancelled('任务已取消')
        if time.monotonic() >= self.deadline:
            raise RepairError('任务执行超时')

    def run(self, args, *, cwd=None, input=None, env=None, check=True):
        self.check()
        command_env = dict(os.environ, GIT_TERMINAL_PROMPT='0', GCM_INTERACTIVE='Never',
                           GIT_NO_REPLACE_OBJECTS='1', GIT_CONFIG_NOSYSTEM='1')
        if env is not None:
            command_env = env
        args = list(args)
        if os.name == 'nt':
            args[0] = shutil.which(str(args[0]), path=command_env.get('PATH')) or args[0]
        options = {'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == 'nt' else {'start_new_session': True}
        with tempfile.TemporaryFile() as output:
            proc = subprocess.Popen([str(a) for a in args], cwd=cwd, env=command_env,
                                    stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
                                    stdout=output, stderr=subprocess.STDOUT, **options)
            try:
                data = input.encode('utf-8') if input is not None else None
                while True:
                    self.check()
                    if output.tell() > 4*1024*1024:
                        raise RepairError('执行输出超过 4 MB 限制')
                    try:
                        proc.communicate(input=data, timeout=0.2)
                        break
                    except subprocess.TimeoutExpired:
                        data = None
            except BaseException:
                if os.name == 'nt':
                    subprocess.run(['taskkill','/PID',str(proc.pid),'/T','/F'], capture_output=True)
                else:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                proc.kill()
                proc.wait()
                raise
            output.seek(0)
            text = output.read(4*1024*1024).decode('utf-8', errors='replace')
        if check and proc.returncode:
            raise RepairError(f'命令执行失败（{proc.returncode}）：{self.clean(text)}')
        return subprocess.CompletedProcess(args, proc.returncode, text)

    def git(self, repo, *args, check=True):
        return self.run(['git','-c','core.hooksPath='+str(Path(repo).parent/'empty-hooks'),
                         '-c','core.fsmonitor=false','-c','core.autocrlf=false','-c','commit.gpgsign=false',*args],
                        cwd=repo, check=check, env=self.git_env()).stdout.strip()
