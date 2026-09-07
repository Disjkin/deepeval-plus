from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class ModelRequest:
    messages: list[dict[str, str]]
    output_schema_name: str
    generation_options: dict[str, Any] = field(default_factory=dict)
    timeout_seconds: int = 120
    trace_id: str = ""


@dataclass
class ModelResponse:
    raw_text: str
    parsed_payload: dict[str, Any] | None
    usage: dict[str, Any] | None = None
    finish_reason: str | None = None
    provider_request_id: str | None = None
    latency_ms: int = 0
    parse_mode: str | None = None
    parse_error: str | None = None
    format_repair_attempted: bool = False
    reasoning_content_present: bool = False


class ModelProvider(Protocol):
    async def generate(self, request: ModelRequest) -> ModelResponse: ...

    async def test_connection(self) -> dict[str, Any]: ...
