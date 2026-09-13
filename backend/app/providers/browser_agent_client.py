from __future__ import annotations

import asyncio
import os
import time
from typing import Any

import httpx

from ..config import load_env_file

class BrowserAgentError(RuntimeError):
    def __init__(self, message: str, *, code: str = "BROWSER_AGENT_ERROR", retryable: bool = True):
        self.code = code
        self.retryable = retryable
        super().__init__(message)


class BrowserAgentClient:
    """评测框架侧的纯 HTTP 客户端，不安装或控制浏览器。"""

    def __init__(self, *, base_url: str, api_key: str | None = None, profile_id: str | None = None, timeout_seconds: float = 30, poll_interval_seconds: float = 1.0, transport: httpx.AsyncBaseTransport | None = None):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key if api_key is not None else (os.getenv("BROWSER_AGENT_API_KEY") or load_env_file().get("BROWSER_AGENT_API_KEY"))
        self.profile_id = profile_id
        self.timeout_seconds = timeout_seconds
        self.poll_interval_seconds = poll_interval_seconds
        self.transport = transport

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["X-Agent-API-Key"] = self.api_key
        return headers

    async def _request(self, method: str, path: str, **kwargs) -> dict[str, Any]:
        headers = self._headers()
        headers.update(kwargs.pop("headers", {}))
        try:
            async with httpx.AsyncClient(base_url=self.base_url, timeout=self.timeout_seconds, transport=self.transport) as client:
                response = await client.request(method, path, headers=headers, **kwargs)
        except httpx.TimeoutException as exc:
            raise BrowserAgentError("Browser Agent HTTP 请求超时；远程任务状态未知，允许使用同一幂等键重试。", code="HTTP_TIMEOUT", retryable=True) from exc
        except httpx.HTTPError as exc:
            raise BrowserAgentError(f"无法连接 Browser Agent: {exc}", code="CONNECTION_ERROR", retryable=True) from exc
        if response.status_code >= 400:
            try:
                detail = response.json().get("detail", {})
                message = detail.get("message") if isinstance(detail, dict) else str(detail)
                code = detail.get("code", "REMOTE_HTTP_ERROR") if isinstance(detail, dict) else "REMOTE_HTTP_ERROR"
            except ValueError:
                message, code = response.text[:500], "REMOTE_HTTP_ERROR"
            raise BrowserAgentError(f"Browser Agent 返回 HTTP {response.status_code}: {message}", code=code, retryable=response.status_code >= 500)
        try:
            return response.json()
        except ValueError as exc:
            raise BrowserAgentError("Browser Agent 返回了不可解析的 JSON", code="INVALID_REMOTE_JSON", retryable=True) from exc

    async def capabilities(self) -> dict[str, Any]:
        return await self._request("GET", "/v1/capabilities")

    async def submit(self, request: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/v1/research-tasks", json=request)

    async def status(self, task_id: str) -> dict[str, Any]:
        return await self._request("GET", f"/v1/research-tasks/{task_id}")

    async def result(self, task_id: str) -> dict[str, Any]:
        return await self._request("GET", f"/v1/research-tasks/{task_id}/result")

    async def cancel(self, task_id: str) -> dict[str, Any]:
        return await self._request("POST", f"/v1/research-tasks/{task_id}/cancel")

    async def resume(self, task_id: str) -> dict[str, Any]:
        return await self._request("POST", f"/v1/research-tasks/{task_id}/resume")

    async def research(self, request: dict[str, Any]) -> dict[str, Any]:
        """提交并轮询同一个远程 task_id；提交超时重试时复用原始幂等键。"""
        try:
            submitted = await self.submit(request)
        except BrowserAgentError as exc:
            if exc.code != "HTTP_TIMEOUT":
                raise
            await asyncio.sleep(min(self.poll_interval_seconds, 1.0))
            submitted = await self.submit(request)
        task_id = submitted.get("task_id")
        if not task_id:
            raise BrowserAgentError("Browser Agent 提交响应缺少 task_id", code="INVALID_SUBMIT_RESPONSE", retryable=True)
        terminal = {"completed", "partial", "failed", "cancelled", "expired"}
        budget = request.get("budget") if isinstance(request.get("budget"), dict) else {}
        wall_timeout = budget.get("wall_timeout_seconds", self.timeout_seconds)
        try:
            max_poll_seconds = max(float(wall_timeout), self.timeout_seconds)
        except (TypeError, ValueError):
            max_poll_seconds = self.timeout_seconds
        deadline = time.monotonic() + max_poll_seconds
        current = submitted
        while current.get("status") not in terminal:
            if time.monotonic() >= deadline:
                raise BrowserAgentError(
                    f"Browser Agent 轮询超过本地上限 {max_poll_seconds:g} 秒，远程任务 {task_id} 仍未结束。",
                    code="POLL_TIMEOUT",
                    retryable=True,
                )
            await asyncio.sleep(min(self.poll_interval_seconds, max(0.0, deadline - time.monotonic())))
            current = await self.status(task_id)
        return await self.result(task_id)
