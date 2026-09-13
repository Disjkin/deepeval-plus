import asyncio
import json

import httpx

from app.providers.chat_completions import ChatCompletionsProvider
from app.providers.model_base import ModelRequest
from app.providers.structured_output import parse_json_object


def test_generic_parser_accepts_raw_fenced_and_embedded_json():
    fence = chr(96) * 3
    assert parse_json_object('{"ok": true}').payload == {"ok": True}
    assert parse_json_object(fence + 'json\n{"ok": true}\n' + fence).mode == "markdown_fence"
    assert parse_json_object('结果如下：{"ok": true}，请检查。').mode == "embedded_json"


def test_auto_mode_falls_back_when_native_json_parameter_is_rejected():
    calls = []
    fence = chr(96) * 3

    async def handler(request: httpx.Request):
        payload = json.loads(request.content)
        calls.append(payload)
        if "response_format" in payload:
            return httpx.Response(400, json={"error": {"message": "unsupported response_format"}})
        content = fence + 'json\n{"ok": true}\n' + fence
        return httpx.Response(200, json={"id": "req-1", "choices": [{"message": {"content": content}, "finish_reason": "stop"}]})

    provider = ChatCompletionsProvider(
        base_url="https://model.test/v1",
        request_path="chat/completions",
        model="test",
        transport=httpx.MockTransport(handler),
    )
    response = asyncio.run(provider.generate(ModelRequest(messages=[{"role": "user", "content": "test"}], output_schema_name="test")))
    assert response.parsed_payload == {"ok": True}
    assert response.parse_mode == "markdown_fence"
    assert len(calls) == 2
    assert "response_format" in calls[0]
    assert "response_format" not in calls[1]


def test_structured_request_repairs_non_json_once():
    calls = 0

    async def handler(request: httpx.Request):
        nonlocal calls
        calls += 1
        content = "这不是 JSON" if calls == 1 else '{"ok": true}'
        return httpx.Response(200, json={"id": f"req-{calls}", "choices": [{"message": {"content": content}, "finish_reason": "stop"}]})

    provider = ChatCompletionsProvider(
        base_url="https://model.test/v1",
        request_path="chat/completions",
        model="test",
        transport=httpx.MockTransport(handler),
    )
    response = asyncio.run(provider.generate_structured(ModelRequest(messages=[{"role": "user", "content": "test"}], output_schema_name="test")))
    assert response.parsed_payload == {"ok": True}
    assert response.format_repair_attempted is True
    assert calls == 2


def test_empty_choices_reports_model_response_error():
    async def handler(request: httpx.Request):
        return httpx.Response(200, json={"id": "req-empty", "choices": [], "error": {"message": "content filtered"}})

    provider = ChatCompletionsProvider(
        base_url="https://model.test/v1",
        request_path="chat/completions",
        model="test",
        transport=httpx.MockTransport(handler),
    )
    try:
        asyncio.run(provider.generate(ModelRequest(messages=[{"role": "user", "content": "test"}], output_schema_name="test")))
    except ValueError as exc:
        assert "缺少 choices" in str(exc)
        assert "content filtered" in str(exc)
    else:
        raise AssertionError("empty choices should raise ValueError")
