from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ParsedJson:
    payload: dict[str, Any]
    mode: str


def preview(value: str, limit: int = 360) -> str:
    text = value.strip().replace("\x00", "")
    return text[:limit] + ("…" if len(text) > limit else "")


def parse_json_object(raw: Any) -> ParsedJson:
    """解析常见模型 JSON 输出，不接受无法明确识别为对象的自由文本。"""
    if isinstance(raw, dict):
        return ParsedJson(raw, "object")
    if not isinstance(raw, str):
        raise ValueError("模型响应不是文本或 JSON 对象")
    text = raw.lstrip("\ufeff").strip()
    if not text:
        raise ValueError("模型返回为空")
    candidates: list[tuple[str, str]] = [("raw_json", text)]
    for match in re.finditer(r"\`\`\`(?:json|JSON)?\s*([\s\S]*?)\`\`\`", text):
        candidates.append(("markdown_fence", match.group(1).strip()))
    embedded = _first_json_object(text)
    if embedded and embedded != text:
        candidates.append(("embedded_json", embedded))
    seen: set[str] = set()
    errors: list[str] = []
    for mode, candidate in candidates:
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        try:
            payload = json.loads(candidate)
        except json.JSONDecodeError as exc:
            errors.append(f"{mode}: {exc.msg}")
            continue
        if isinstance(payload, dict):
            return ParsedJson(payload, mode)
        errors.append(f"{mode}: 顶层不是对象")
    detail = "；".join(errors[:3]) or "未找到 JSON 对象"
    raise ValueError(f"无法解析 JSON 对象（{detail}）")


def _first_json_object(text: str) -> str | None:
    start = text.find("{")
    while start >= 0:
        depth = 0
        quoted = False
        escaped = False
        for index in range(start, len(text)):
            char = text[index]
            if quoted:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    quoted = False
                continue
            if char == '"':
                quoted = True
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    return text[start : index + 1]
        start = text.find("{", start + 1)
    return None
