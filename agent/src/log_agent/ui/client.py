"""页面访问 agent 的 HTTP 客户端。不 import 分析器，方便单独测试。"""

from __future__ import annotations

from typing import Optional

import httpx


class AgentError(Exception):
    """连不上 agent，或 agent 返回了 4xx/5xx。页面只展示这条消息。"""


class AgentClient:
    def __init__(self, base_url: str, transport: httpx.BaseTransport | None = None):
        self.base_url = base_url.rstrip("/") or "http://127.0.0.1:8088"
        # transport 只给测试替换网络；页面不传。
        self._transport = transport

    def health(self) -> dict:
        return self._request("GET", "/api/health", timeout=10)

    def overview(self, window: str) -> dict:
        return self._request("GET", "/api/projects/overview", timeout=10, params={"window": window})

    def labels(
        self,
        project: str,
        window: Optional[str] = None,
        *,
        start: Optional[str] = None,
        end: Optional[str] = None,
    ) -> dict:
        """按项目取环境、服务、主机。有 start/end 时按这段时间，否则用 window。"""
        params = {"project": project}
        if window:
            params["window"] = window
        if start:
            params["start"] = start
        if end:
            params["end"] = end
        return self._request("GET", "/api/projects/labels", timeout=10, params=params)

    def query_logs(self, body: dict) -> dict:
        return self._request("POST", "/api/logs/query", timeout=30, json=body)

    def analyze(self, body: dict) -> dict:
        return self._request("POST", "/api/logs/analyze", timeout=90, json=body)

    def llm_settings(self) -> dict:
        """读取模型配置。响应里没有密钥明文。"""
        return self._request("GET", "/api/settings/llm", timeout=10)

    def save_llm_settings(self, body: dict) -> dict:
        """保存模型配置。api_key 为空时服务端沿用旧密钥。"""
        return self._request("PUT", "/api/settings/llm", timeout=10, json=body)

    def code_lookup_settings(self) -> dict:
        """读取源码查找开关和目录。"""
        return self._request("GET", "/api/settings/code-lookup", timeout=10)

    def save_code_lookup_settings(self, body: dict) -> dict:
        """整表保存源码查找。下一次分析直接读库。"""
        return self._request("PUT", "/api/settings/code-lookup", timeout=10, json=body)

    def mail_settings(self) -> dict:
        """读取项目和收件邮箱。"""
        return self._request("GET", "/api/settings/mail", timeout=10)

    def save_mail_settings(self, body: dict) -> dict:
        """整表保存项目邮箱。"""
        return self._request("PUT", "/api/settings/mail", timeout=10, json=body)

    def alerts(
        self,
        project: Optional[str] = None,
        *,
        start: Optional[str] = None,
        end: Optional[str] = None,
        keyword: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> dict:
        """查已保存的告警。时间、关键字都可选。"""
        params = {}
        if project:
            params["project"] = project
        if start:
            params["start"] = start
        if end:
            params["end"] = end
        if keyword:
            params["keyword"] = keyword
        if limit:
            params["limit"] = limit
        return self._request("GET", "/api/alerts", timeout=10, params=params or None)

    def _request(self, method: str, path: str, *, timeout: float, json=None, params=None):
        url = self.base_url + path
        client_kwargs = {"timeout": timeout}
        if self._transport is not None:
            client_kwargs["transport"] = self._transport
        try:
            with httpx.Client(**client_kwargs) as http:
                response = http.request(method, url, json=json, params=params)
        except httpx.HTTPError as exc:
            raise AgentError(f"无法连接 agent（{self.base_url}）: {exc}") from exc
        if response.status_code >= 400:
            raise AgentError(_error_detail(response))
        try:
            return response.json()
        except ValueError as exc:
            raise AgentError("agent 返回的不是 JSON") from exc


def _error_detail(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        text = response.text.strip()
        return text or f"HTTP {response.status_code}"
    detail = payload.get("detail") if isinstance(payload, dict) else None
    if detail is None:
        return f"HTTP {response.status_code}"
    if isinstance(detail, str):
        return detail
    return str(detail)
