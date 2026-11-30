"""Grafana/Loki 接入参数和无副作用的健康检查。"""
from __future__ import annotations

from urllib.parse import urlsplit
import httpx
from pydantic import BaseModel

class GrafanaSettingsError(Exception):
    """服务地址不可用作 HTTP(S) 根地址。"""

class GrafanaUpdate(BaseModel):
    grafana_url: str
    loki_url: str

def normalize_url(value: str, name: str) -> str:
    text = value.strip().rstrip("/")
    try:
        parsed = urlsplit(text)
        port = parsed.port
        httpx.URL(text)
    except (ValueError, httpx.InvalidURL) as exc:
        raise GrafanaSettingsError(f"{name} 地址格式无效。") from exc
    if (
        parsed.scheme not in ("http", "https") or not parsed.hostname
        or parsed.username is not None or parsed.password is not None
        or parsed.query or parsed.fragment or "?" in text or "#" in text
        or any(char.isspace() or not char.isprintable() for char in text) or "\\" in text
        or (port is not None and port < 1)
    ):
        raise GrafanaSettingsError(f"{name} 须为有效的 HTTP(S) 地址，不含账号、密码、查询参数或片段。")
    return text

def probe_connections(settings: GrafanaUpdate, *, http_client: httpx.Client | None = None) -> dict:
    grafana = normalize_url(settings.grafana_url, "Grafana")
    loki = normalize_url(settings.loki_url, "Loki")
    http = http_client or httpx.Client(timeout=httpx.Timeout(5.0, connect=3.0), follow_redirects=False)
    try:
        return {
            "grafana": _probe(http, grafana + "/api/health", "Grafana"),
            "loki": _probe(http, loki + "/ready", "Loki"),
        }
    finally:
        if http_client is None:
            http.close()


def _probe(http: httpx.Client, url: str, service: str) -> dict:
    try:
        response = http.get(url, follow_redirects=False)
        if response.status_code != 200:
            return {"ok": False, "message": f"{service} 返回 HTTP {response.status_code}，请检查地址、服务状态或访问限制。"}
        if service == "Grafana":
            payload = response.json()
            healthy = isinstance(payload, dict) and payload.get("database") == "ok"
        else:
            healthy = response.text.strip().lower() == "ready"
        if not healthy:
            return {"ok": False, "message": f"{service} 未返回预期的健康响应，请检查地址和反向代理路径。"}
        return {"ok": True, "message": f"{service} 连接正常，服务已就绪。"}
    except httpx.TimeoutException:
        return {"ok": False, "message": f"{service} 连接超时，请检查后端到服务的网络。"}
    except (httpx.HTTPError, httpx.InvalidURL):
        return {"ok": False, "message": f"{service} 连接失败，请检查地址、证书和网络。"}
    except ValueError:
        return {"ok": False, "message": f"{service} 未返回预期的健康响应，请检查地址和反向代理路径。"}
