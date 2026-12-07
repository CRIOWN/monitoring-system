"""Per-command credential broker. The child receives a capability, never the Git password."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import os
from pathlib import Path
import secrets
import sys
import tempfile
import threading

from .credentials import CredentialStore
from .runner import execution_env


class GitAuth:
    def __init__(self,store=None):
        self.store = store or CredentialStore()

    @contextmanager
    def environment(self,identifier,repository):
        self.store.metadata(identifier,repository)
        token = secrets.token_urlsafe(32)
        store = self.store
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                supplied = self.headers.get('Authorization','')
                if not hmac.compare_digest(supplied,'Bearer '+token) or self.path not in ('/username','/password'):
                    self.send_error(403)
                    return
                try:
                    value = (store.metadata(identifier,repository)['username'] if self.path == '/username'
                             else store.password(identifier,repository)).encode('utf-8')
                except ValueError:
                    self.send_error(403)
                    return
                self.send_response(200)
                self.send_header('Content-Type','text/plain; charset=utf-8')
                self.send_header('Cache-Control','no-store')
                self.send_header('Content-Length',str(len(value)))
                self.end_headers()
                self.wfile.write(value)
            def log_message(self,*args):
                pass
        server = ThreadingHTTPServer(('127.0.0.1',0),Handler)
        thread = threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        with tempfile.TemporaryDirectory(prefix='monitoring-git-auth-') as temporary:
            folder = Path(temporary)
            helper = Path(__file__).with_name('git_askpass.py').resolve()
            if os.name == 'nt':
                launcher = folder/'askpass.cmd'
                launcher.write_text('@echo off\r\n"'+sys.executable+'" "'+str(helper)+'" "%~1"\r\n',encoding='utf-8')
            else:
                import shlex
                launcher = folder/'askpass'
                launcher.write_text('#!/bin/sh\nexec '+shlex.quote(sys.executable)+' '+shlex.quote(str(helper))+' "$@"\n')
                launcher.chmod(0o700)
            env = execution_env()
            env.update(GIT_ASKPASS=str(launcher),GIT_CONFIG_GLOBAL=os.devnull,GIT_CONFIG_NOSYSTEM='1',LC_ALL='C',
                       MONITORING_GIT_AUTH_PORT=str(server.server_port),MONITORING_GIT_AUTH_TOKEN=token)
            config = [('credential.helper',''),('credential.useHttpPath','true'),('http.followRedirects','false'),
                      ('http.extraHeader','')]
            env['GIT_CONFIG_COUNT'] = str(len(config))
            for index,(key,value) in enumerate(config):
                env['GIT_CONFIG_KEY_'+str(index)] = key
                env['GIT_CONFIG_VALUE_'+str(index)] = value
            if os.environ.get('GIT_SSL_CAINFO'):
                env['GIT_SSL_CAINFO'] = os.environ['GIT_SSL_CAINFO']
            try:
                yield env
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)
