from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from ..domain.models import CaseSnapshot, Category, Dataset, EvaluationMode
from .xlsx_attachments import extract_case_attachments


HEADER_ALIASES = {
    "case_id": {"case_id", "case id", "编号", "案例id", "案例 ID"},
    "category": {"category", "类别", "类型"},
    "query": {"query", "问题", "用户问题", "prompt"},
    "answer": {"answer", "回答", "模型回答", "response"},
    "history": {"history", "历史", "历史对话", "上下文", "多轮上下文"},
    "reference_material": {"reference_material", "参考材料", "参考答案", "reference"},
    "evaluation_as_of": {"evaluation_as_of", "评测基准日期", "基准日期", "as_of"},
    "files": {"files", "file", "attachments", "attachment", "document", "documents", "文件", "附件", "文档", "材料"},
}


def _header_key(value: Any) -> str:
    return str(value or "").strip().lower().replace("\n", " ")


def _category(value: Any, default: Category | None) -> Category:
    raw = str(value or "").strip()
    aliases = {
        "知识问答": Category.KNOWLEDGE_QA,
        "knowledge_qa": Category.KNOWLEDGE_QA,
        "知识问答类": Category.KNOWLEDGE_QA,
        "文化创作": Category.CULTURAL_CREATION,
        "cultural_creation": Category.CULTURAL_CREATION,
        "文化创作类": Category.CULTURAL_CREATION,
        "文档理解": Category.DOCUMENT_UNDERSTANDING,
        "document_understanding": Category.DOCUMENT_UNDERSTANDING,
        "文档理解类": Category.DOCUMENT_UNDERSTANDING,
    }
    if raw in aliases:
        return aliases[raw]
    if not raw and default:
        return default
    raise ValueError(f"未知类别: {raw or '<空>'}")


def _evaluation_mode(value: EvaluationMode | str | None) -> EvaluationMode:
    if isinstance(value, EvaluationMode):
        return value
    raw = str(value or EvaluationMode.SINGLE_TURN.value).strip()
    aliases = {
        "单轮": EvaluationMode.SINGLE_TURN,
        "single_turn": EvaluationMode.SINGLE_TURN,
        "single": EvaluationMode.SINGLE_TURN,
        "多轮": EvaluationMode.MULTI_TURN,
        "multi_turn": EvaluationMode.MULTI_TURN,
        "multi": EvaluationMode.MULTI_TURN,
    }
    if raw in aliases:
        return aliases[raw]
    raise ValueError(f"未知评测模式: {raw or '<空>'}")


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _as_date(value: Any, fallback: date) -> date:
    if value in (None, ""):
        return fallback
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip()[:10])
    except ValueError as exc:
        raise ValueError(f"无法解析评测基准日期: {value}") from exc


def _cell_value(cells, index: int) -> Any:
    return cells[index].value if index < len(cells) else None


def import_xlsx(path: str | Path, *, sheet_name: str | None = None, default_category: Category | str | None = None, attachment_dir: str | Path | None = None, evaluation_mode: EvaluationMode | str | None = None) -> Dataset:
    path = Path(path)
    mode = _evaluation_mode(evaluation_mode)
    workbook = load_workbook(path, read_only=True, data_only=False)
    try:
        if not workbook.sheetnames:
            raise ValueError("工作簿没有工作表")
        sheet_name = sheet_name or workbook.sheetnames[0]
        if sheet_name not in workbook.sheetnames:
            raise ValueError(f"不存在工作表: {sheet_name}")
        sheet = workbook[sheet_name]
        rows = list(sheet.iter_rows(values_only=False))
    finally:
        workbook.close()
    if not rows:
        raise ValueError("工作表为空")
    headers = [_as_text(cell.value).strip() for cell in rows[0]]
    normalized = {_header_key(value): index for index, value in enumerate(headers) if value}
    mapping: dict[str, int] = {}
    for field, aliases in HEADER_ALIASES.items():
        for alias in aliases:
            if _header_key(alias) in normalized:
                mapping[field] = normalized[_header_key(alias)]
                break
    if "query" not in mapping or "answer" not in mapping:
        raise ValueError("缺少必需列 query/answer（可使用问题/回答中文列名）")
    if mode is EvaluationMode.MULTI_TURN and "history" not in mapping:
        raise ValueError("多轮评测缺少必需列 history（可使用历史/历史对话/上下文中文列名）")
    if "category" not in mapping and default_category is None:
        raise ValueError("缺少 category 列，或导入时提供统一类别")
    default = None if default_category is None else _category(default_category, None)
    id_material = path.read_bytes() + b"\0sheet:" + sheet_name.encode("utf-8") + b"\0mode:" + mode.value.encode("utf-8")
    dataset_id = f"dataset_{hashlib.sha256(id_material).hexdigest()[:12]}"
    attachments_by_row = {}
    if "files" in mapping:
        attachments_by_row = extract_case_attachments(
            path,
            sheet_name=sheet_name,
            file_column=mapping["files"] + 1,
            dataset_id=dataset_id,
            attachment_dir=attachment_dir or path.parent / "document_files",
        )
    cases: list[CaseSnapshot] = []
    used_ids: set[str] = set()
    today = date.today()
    for row_number, cells in enumerate(rows[1:], start=2):
        formula_columns = [headers[index] for index, cell in enumerate(cells) if index < len(headers) and cell.data_type == "f"]
        if formula_columns:
            raise ValueError(f"第 {row_number} 行包含公式列 {', '.join(formula_columns)}；请先转换为文本值")
        values = {header: (cells[index].value if index < len(cells) else None) for index, header in enumerate(headers) if header}
        if not any(value not in (None, "") for value in values.values()):
            continue
        query = _as_text(_cell_value(cells, mapping["query"])).strip()
        if not query:
            raise ValueError(f"第 {row_number} 行 query 为空")
        case_id = _as_text(_cell_value(cells, mapping["case_id"])).strip() if "case_id" in mapping else f"row-{row_number}"
        if not case_id:
            case_id = f"row-{row_number}"
        if case_id in used_ids:
            raise ValueError(f"第 {row_number} 行 case_id 重复: {case_id}")
        used_ids.add(case_id)
        category = _category(_cell_value(cells, mapping["category"]), default) if "category" in mapping else default
        if category is None:
            raise ValueError(f"第 {row_number} 行类别为空")
        attachments = attachments_by_row.get(row_number, [])
        if category is Category.DOCUMENT_UNDERSTANDING and "files" not in mapping:
            raise ValueError("文档理解评测集必须包含 files/文件/附件 列")
        if category is Category.DOCUMENT_UNDERSTANDING and not attachments:
            raise ValueError(f"第 {row_number} 行是文档理解，但文件列没有可解析的嵌入附件")
        answer = _as_text(_cell_value(cells, mapping["answer"]))
        history = None
        if "history" in mapping:
            history = _as_text(_cell_value(cells, mapping["history"])).strip() or None
        if mode is EvaluationMode.MULTI_TURN and not history:
            raise ValueError(f"第 {row_number} 行 history 为空；多轮评测需要把当前轮之前的对话历史放入 history 单元格")
        reference = _as_text(_cell_value(cells, mapping["reference_material"])) or None if "reference_material" in mapping else None
        as_of = _as_date(_cell_value(cells, mapping["evaluation_as_of"]), today) if "evaluation_as_of" in mapping else today
        content = json.dumps({"case_id": case_id, "category": category.value, "mode": mode.value, "history": history, "query": query, "answer": answer, "row": row_number}, ensure_ascii=False, sort_keys=True)
        cases.append(CaseSnapshot(
            dataset_id=dataset_id,
            source_sheet=sheet_name,
            source_row=row_number,
            original_case_id=case_id,
            category=category,
            query=query,
            answer=answer,
            history=history if mode is EvaluationMode.MULTI_TURN else None,
            reference_material=reference,
            evaluation_as_of=as_of,
            attachments=attachments,
            original_columns=values,
            content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
        ))
    if not cases:
        raise ValueError("没有可导入的非空 case")
    return Dataset(id=dataset_id, filename=path.name, source_sheet=sheet_name, evaluation_mode=mode, cases=cases, headers=headers)
