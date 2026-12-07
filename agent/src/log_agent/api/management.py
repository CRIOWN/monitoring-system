"""Management endpoints are local-only unless an explicit token and HTTPS are used."""
import hmac
import ipaddress
import os
from urllib.parse import urlsplit

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse


def is_loopback(host):
    if (host or '').lower() == 'localhost':
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class ManagementGuard(BaseHTTPMiddleware):
    async def dispatch(self,request,call_next):
        path = request.url.path
        protected = (path.startswith('/api/settings/') or
                     (path.startswith('/api/repairs') and request.method != 'GET') or
                     (path.startswith('/api/alerts/') and path.endswith('/reanalyze')))
        if not protected:
            return await call_next(request)
        local = bool(request.client and is_loopback(request.client.host) and is_loopback(request.url.hostname))
        token = os.environ.get('MANAGEMENT_TOKEN','')
        if not local and (not token or request.url.scheme != 'https'):
            return JSONResponse({'detail':'管理接口仅允许本机访问；远程管理需要配置管理令牌并使用 HTTPS。'},status_code=403)
        if token and not hmac.compare_digest(request.headers.get('X-Management-Token','').encode(),token.encode()):
            return JSONResponse({'detail':'请输入有效的管理令牌。'},status_code=401)
        origin = request.headers.get('origin')
        if origin:
            allowed = {value.strip().rstrip('/') for value in os.environ.get('MANAGEMENT_ALLOWED_ORIGINS','').split(',') if value.strip()}
            try:
                parsed = urlsplit(origin)
                same_local = local and parsed.scheme in ('http','https') and is_loopback(parsed.hostname)
                same_origin = origin.rstrip('/') == str(request.base_url).rstrip('/')
                permitted = same_local or same_origin or origin.rstrip('/') in allowed
            except ValueError:
                permitted = False
            if not permitted:
                return JSONResponse({'detail':'不允许该页面来源调用管理接口。'},status_code=403)
        return await call_next(request)
