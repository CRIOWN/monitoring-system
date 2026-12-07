"""Static Git askpass client; prints a secret only to the requesting Git process."""
import os
import sys
import urllib.request


def main():
    prompt = ' '.join(sys.argv[1:]).strip().lower()
    field = 'username' if prompt.startswith('username') else 'password' if prompt.startswith('password') else ''
    port = os.environ.get('MONITORING_GIT_AUTH_PORT','')
    token = os.environ.get('MONITORING_GIT_AUTH_TOKEN','')
    if not field or not port.isdigit() or not token:
        return 1
    try:
        request = urllib.request.Request('http://127.0.0.1:'+port+'/'+field,headers={'Authorization':'Bearer '+token})
        # Never send credential broker traffic through an inherited HTTP proxy.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(request,timeout=5) as response:
            value = response.read(16384).decode('utf-8')
        sys.stdout.buffer.write(value.encode('utf-8')+b'\n')
        return 0
    except Exception:
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
