from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx

from .model_base import ModelRequest, ModelResponse
from .structured_output import parse_json_object, preview


def build_url(base_url: str, request_path: str) -> str:
    return f"{base_url.rstrip('/')}/{request_path.lstrip('/')}"


def _first_choice(data: dict[str, Any]) -> dict[str, Any]:
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        error = data.get("error")
        if isinstance(error, dict):
            detail = error.get("message") or error.get("code") or error
        else:
            detail = error or preview(str(data))
        raise ValueError(f"模型响应缺少 choices：{detail}")
    choice = choices[0]
    if not isinstance(choice, dict):
        raise ValueError(f"模型响应 choices[0] 不是对象：{preview(str(choice))}")
    return choice


class ChatCompletionsProvider:
    """OpenAI 兼容 Chat Completions 客户端，带通用结构化输出回退。"""

    def __init__(
        self,
        *,
        base_url: str,
        request_path: str,
        model: str,
        api_key: str | None = None,
        timeout_seconds: int = 120,
        max_output_tokens: int = 6000,
        temperature: float | None = None,
        structured_output_mode: str = "auto",
        reasoning_effort: str | None = None,
        extra_body: dict[str, Any] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        max_retries: int = 2,
        request_semaphore: asyncio.Semaphore | None = None,
    ):
        self.url = build_url(base_url, request_path)
        self.model = model
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.max_output_tokens = max_output_tokens
        self.temperature = temperature
        self.structured_output_mode = structured_output_mode
        self.reasoning_effort = reasoning_effort
        self.extra_body = extra_body or {}
        self.transport = transport
        self.max_retries = max(0, max_retries)
        self.request_semaphore = request_semaphore

    def _mode(self) -> str:
        mode = (self.structured_output_mode or "auto").strip().lower()
        # 旧档案默认使用 prompt_json；升级后自动获得原生 JSON 尝试 + 回退能力。
        if mode in {"prompt_json", "auto"}:
            return "auto"
        if mode in {"native_json", "native_json_object", "json_object"}:
            return "native_json_object"
        if mode in {"disabled", "text"}:
            return "disabled"
        return "auto"

    def _payload(self, request: ModelRequest, *, use_native_json: bool) -> dict[str, Any]:
        payload = dict(self.extra_body)
        options = {key: value for key, value in request.generation_options.items() if not key.startswith("_")}
        payload.update({"model": self.model, "messages": request.messages, "stream": False})
        payload.update({key: value for key, value in options.items() if key not in {"model", "messages", "stream"}})
        if self.temperature is not None and "temperature" not in payload:
            payload["temperature"] = self.temperature
        if self.reasoning_effort and "reasoning_effort" not in payload:
            payload["reasoning_effort"] = self.reasoning_effort
        if use_native_json and "response_format" not in payload:
            payload["response_format"] = {"type": "json_object"}
        return payload

    async def _post(self, payload: dict[str, Any]) -> tuple[httpx.Response, dict[str, Any]]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        async def do_request():
            last_error = None
            for attempt in range(self.max_retries + 1):
                try:
                    async with httpx.AsyncClient(timeout=self.timeout_seconds, transport=self.transport) as client:
                        response = await client.post(self.url, headers=headers, json=payload)
                        if response.status_code == 429 or response.status_code >= 500:
                            response.raise_for_status()
                        response.raise_for_status()
                        return response, response.json()
                except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError, httpx.HTTPStatusError) as exc:
                    last_error = exc
                    status = getattr(getattr(exc, "response", None), "status_code", None)
                    retryable = isinstance(exc, (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError)) or status == 429 or (status is not None and status >= 500)
                    if not retryable or attempt >= self.max_retries:
                        raise
                    await asyncio.sleep(min(2 ** attempt, 8))
            raise last_error
        if self.request_semaphore:
            async with self.request_semaphore:
                return await do_request()
        return await do_request()

    async def generate(self, request: ModelRequest) -> ModelResponse:
        mode = self._mode()
        force_native = bool(request.generation_options.get("_force_native_json"))
        use_native = force_native or mode in {"auto", "native_json_object"}
        started = time.perf_counter()
        try:
            _response, data = await self._post(self._payload(request, use_native_json=use_native))
        except httpx.HTTPStatusError as exc:
            # 对不支持 response_format 的兼容接口，自动退回纯提示词 JSON。
            if use_native and mode == "auto" and exc.response.status_code in {400, 404, 415, 422}:
                fallback_payload = self._payload(request, use_native_json=False)
                fallback_payload.pop("reasoning_effort", None)
                _response, data = await self._post(fallback_payload)
                use_native = False
            elif self.reasoning_effort and exc.response.status_code in {400, 404, 415, 422}:
                fallback_payload = self._payload(request, use_native_json=use_native)
                fallback_payload.pop("reasoning_effort", None)
                _response, data = await self._post(fallback_payload)
            else:
                raise
        choice = _first_choice(data)
        message = choice.get("message", {})
        if not isinstance(message, dict):
            message = {}
        raw = message.get("content", "")
        reasoning_content = message.get("reasoning_content")
        raw_text = raw if isinstance(raw, str) else str(raw)
        parsed = None
        parse_mode = None
        parse_error = None
        if not raw_text.strip() and reasoning_content:
            parse_error = "模型只返回了推理内容，未返回最终 content；请提高输出上限，或在该模型档案的额外请求参数中关闭推理。"
        else:
            try:
                parsed_result = parse_json_object(raw)
                parsed = parsed_result.payload
                parse_mode = parsed_result.mode
            except ValueError as exc:
                parse_error = str(exc)
        return ModelResponse(
            raw_text=raw_text,
            parsed_payload=parsed,
            usage=data.get("usage"),
            finish_reason=choice.get("finish_reason"),
            provider_request_id=data.get("id") or data.get("request_id"),
            latency_ms=round((time.perf_counter() - started) * 1000),
            parse_mode=parse_mode,
            parse_error=parse_error,
            reasoning_content_present=bool(reasoning_content),
        )

    async def generate_structured(self, request: ModelRequest, *, max_format_repairs: int = 1) -> ModelResponse:
        result = await self.generate(request)
        if result.parsed_payload is not None or max_format_repairs <= 0:
            return result
        repair_message = (
            "上一次输出无法解析为 JSON 对象。只返回一个有效 JSON 对象；不要 Markdown 代码块、解释或额外文字。"
            f"解析错误：{result.parse_error or '未知'}。保持原任务结论，不要重新解释规则。"
        )
        repair_request = ModelRequest(
            messages=[
                *request.messages,
                {"role": "assistant", "content": result.raw_text},
                {"role": "user", "content": repair_message},
            ],
            output_schema_name=request.output_schema_name,
            generation_options={**request.generation_options, "_force_native_json": True},
            timeout_seconds=request.timeout_seconds,
            trace_id=f"{request.trace_id}:format-repair",
        )
        repaired = await self.generate(repair_request)
        repaired.format_repair_attempted = True
        return repaired

    async def repair_structured(self, request: ModelRequest, previous: ModelResponse, validation_error: str) -> ModelResponse:
        """在 JSON 可解析但不符合调用方 Schema 时，最多调用一次的定向格式修正。"""
        repair_request = ModelRequest(
            messages=[
                *request.messages,
                {"role": "assistant", "content": previous.raw_text},
                {
                    "role": "user",
                    "content": (
                        "上一次输出的 JSON 不符合契约。只返回修正后的一个 JSON 对象，不要解释或 Markdown；"
                        "保留原任务结论，不要扩展 checklist。"
                        f"契约错误：{validation_error}"
                    ),
                },
            ],
            output_schema_name=request.output_schema_name,
            generation_options={**request.generation_options, "_force_native_json": True},
            timeout_seconds=request.timeout_seconds,
            trace_id=f"{request.trace_id}:schema-repair",
        )
        repaired = await self.generate(repair_request)
        repaired.format_repair_attempted = True
        return repaired

    async def test_connection(self) -> dict[str, Any]:
        result = await self.generate_structured(ModelRequest(
            messages=[{"role": "user", "content": "只返回 JSON：{\"ok\": true}"}],
            output_schema_name="connection_test",
            generation_options={"temperature": 0, "max_tokens": min(max(self.max_output_tokens, 128), 256)},
            timeout_seconds=min(self.timeout_seconds, 30),
            trace_id="connection-test",
        ))
        return {
            "ok": isinstance(result.parsed_payload, dict),
            "latency_ms": result.latency_ms,
            "provider_request_id": result.provider_request_id,
            "structured_output_mode": self._mode(),
            "parse_mode": result.parse_mode,
            "parse_error": result.parse_error,
            "format_repair_attempted": result.format_repair_attempted,
            "raw_response_preview": preview(result.raw_text),
            "reasoning_content_present": result.reasoning_content_present,
        }
