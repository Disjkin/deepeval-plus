from __future__ import annotations

import base64
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from openpyxl import load_workbook

from ..domain.models import CaseAttachment, CaseSnapshot, Evidence, new_id


OCR_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg"}
DOCX_EXTENSIONS = {".docx"}
XLSX_EXTENSIONS = {".xlsx", ".xlsm"}


class DocumentEvidenceService:
    def __init__(self, *, ocr_base_url: str, ocr_api_key: str | None, ocr_model: str = "glm-ocr", timeout_seconds: float = 300):
        self.ocr_base_url = ocr_base_url
        self.ocr_api_key = ocr_api_key
        self.ocr_model = ocr_model
        self.timeout_seconds = timeout_seconds

    async def collect(self, *, run_id: str, case: CaseSnapshot) -> tuple[list[Evidence], list[dict[str, Any]], dict[str, Any]]:
        evidence: list[Evidence] = []
        unresolved: list[dict[str, Any]] = []
        parsed_files: list[dict[str, Any]] = []
        if not case.attachments:
            return [], [{"claim_id": f"document_{case.id}", "reason": "文档理解 case 没有关联附件。"}], {"provider": "document_files"}
        for attachment in case.attachments:
            try:
                chunks = await self._chunks_for_attachment(attachment)
            except Exception as exc:
                unresolved.append({"claim_id": attachment.id, "reason": f"{attachment.filename}: {type(exc).__name__}: {str(exc)[:300]}"})
                parsed_files.append({"attachment_id": attachment.id, "filename": attachment.filename, "status": "failed"})
                continue
            if not chunks:
                unresolved.append({"claim_id": attachment.id, "reason": f"{attachment.filename}: 未提取到可用文本。"})
                parsed_files.append({"attachment_id": attachment.id, "filename": attachment.filename, "status": "empty"})
                continue
            parsed_files.append({"attachment_id": attachment.id, "filename": attachment.filename, "status": "success", "chunk_count": len(chunks)})
            for chunk in chunks:
                text = chunk["text"].strip()
                if not text:
                    continue
                evidence.append(Evidence(
                    id=new_id("evidence"),
                    run_id=run_id,
                    source_type="document",
                    url=None,
                    title=f"{attachment.filename} {chunk.get('label', '')}".strip(),
                    excerpt=text[:1600],
                    content_hash=hashlib.sha256(text.encode("utf-8")).hexdigest(),
                    fetched_at=datetime.now(timezone.utc),
                    query_text=case.query,
                    target_time=case.evaluation_as_of.isoformat(),
                    retrieval_status="success",
                    provenance={
                        "attachment_id": attachment.id,
                        "filename": attachment.filename,
                        "extension": attachment.extension,
                        "source_row": attachment.source_row,
                        "anchor_cell": attachment.anchor_cell,
                        **{key: value for key, value in chunk.items() if key != "text"},
                    },
                ))
        return evidence, unresolved, {"provider": "document_files", "parsed_files": parsed_files}

    async def _chunks_for_attachment(self, attachment: CaseAttachment) -> list[dict[str, Any]]:
        extension = attachment.extension.lower()
        path = Path(attachment.storage_path)
        if extension in OCR_EXTENSIONS:
            return await self._ocr_chunks(path, attachment)
        if extension in DOCX_EXTENSIONS:
            return self._docx_chunks(path)
        if extension in XLSX_EXTENSIONS:
            return self._xlsx_chunks(path)
        return [{"label": "附件文本", "text": f"暂不支持解析该附件类型：{attachment.filename}"}]

    async def _ocr_chunks(self, path: Path, attachment: CaseAttachment) -> list[dict[str, Any]]:
        if not self.ocr_api_key:
            raise RuntimeError("未配置 GLM-OCR API Key")
        payload = {
            "model": self.ocr_model,
            "file": {
                "file_name": attachment.filename,
                "file_data": base64.b64encode(path.read_bytes()).decode("ascii"),
            },
        }
        headers = {"Authorization": f"Bearer {self.ocr_api_key}", "Content-Type": "application/json"}
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            response = await client.post(self.ocr_base_url, headers=headers, json=payload)
            response.raise_for_status()
            data = response.json()
        return _chunks_from_ocr_response(data)

    @staticmethod
    def _docx_chunks(path: Path) -> list[dict[str, Any]]:
        try:
            from docx import Document
        except ImportError as exc:
            raise RuntimeError("缺少 python-docx 依赖，无法解析 Word 附件") from exc
        document = Document(path)
        parts: list[str] = []
        for paragraph in document.paragraphs:
            text = paragraph.text.strip()
            if text:
                parts.append(text)
        for table_index, table in enumerate(document.tables, start=1):
            rows = []
            for row in table.rows:
                rows.append(" | ".join(cell.text.strip() for cell in row.cells))
            if rows:
                parts.append(f"[表格 {table_index}]\n" + "\n".join(rows))
        return _chunk_text("\n\n".join(parts), label="Word 文档")

    @staticmethod
    def _xlsx_chunks(path: Path) -> list[dict[str, Any]]:
        workbook = load_workbook(path, read_only=True, data_only=True)
        try:
            chunks = []
            for sheet in workbook.worksheets:
                lines = []
                for row in sheet.iter_rows(values_only=True):
                    values = [str(value).strip() for value in row if value not in (None, "")]
                    if values:
                        lines.append(" | ".join(values))
                chunks.extend(_chunk_text("\n".join(lines), label=f"Sheet: {sheet.title}", extra={"sheet": sheet.title}))
            return chunks
        finally:
            workbook.close()


def _chunks_from_ocr_response(data: Any) -> list[dict[str, Any]]:
    candidates: list[Any] = []
    if isinstance(data, dict):
        for key in ("md_results", "pages", "results", "data"):
            value = data.get(key)
            if isinstance(value, list):
                candidates = value
                break
        if not candidates and isinstance(data.get("result"), dict):
            return _chunks_from_ocr_response(data["result"])
    if not candidates:
        text = _text_from_unknown(data)
        return _chunk_text(text, label="OCR 文本")
    chunks: list[dict[str, Any]] = []
    for index, item in enumerate(candidates, start=1):
        if isinstance(item, dict):
            text = str(item.get("content") or item.get("md_content") or item.get("markdown") or item.get("text") or "")
            page = item.get("page") or item.get("page_no") or item.get("page_number") or index
        else:
            text = str(item)
            page = index
        chunks.extend(_chunk_text(text, label=f"第 {page} 页", extra={"page": page}))
    return chunks


def _text_from_unknown(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return "\n".join(_text_from_unknown(item) for item in value.values())
    if isinstance(value, list):
        return "\n".join(_text_from_unknown(item) for item in value)
    return ""


def _chunk_text(text: str, *, label: str, extra: dict[str, Any] | None = None, size: int = 3500) -> list[dict[str, Any]]:
    text = "\n".join(line.rstrip() for line in text.splitlines()).strip()
    if not text:
        return []
    chunks = []
    for index in range(0, len(text), size):
        chunk_index = len(chunks) + 1
        chunks.append({
            "label": f"{label} #{chunk_index}" if len(text) > size else label,
            "chunk_index": chunk_index,
            "text": text[index:index + size],
            **(extra or {}),
        })
    return chunks
