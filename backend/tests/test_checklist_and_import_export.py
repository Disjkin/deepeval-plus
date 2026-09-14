from datetime import date
from io import BytesIO
import zipfile

import pytest
from openpyxl import Workbook, load_workbook

from app.domain.models import CaseResult, Category, Dataset, EvaluationMode, ExecutionStatus, Run, RunConfig, RunStatus
from app.services.checklist_service import parse_checklist
from app.services.export import MAIN_COLUMNS, export_run
from app.services.imports import import_xlsx


def _docx_bytes(text: str) -> bytes:
    from docx import Document

    document = Document()
    document.add_paragraph(text)
    stream = BytesIO()
    document.save(stream)
    return stream.getvalue()


def _inject_embedded_file(path, *, filename: str, data: bytes, row_zero_based: int, col_zero_based: int) -> None:
    with zipfile.ZipFile(path, "r") as source:
        entries = {name: source.read(name) for name in source.namelist()}
    sheet_rels = "xl/worksheets/_rels/sheet1.xml.rels"
    entries[sheet_rels] = b"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rIdDocDrawing" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing" Target="../drawings/drawing1.xml"/>
</Relationships>"""
    entries["xl/drawings/drawing1.xml"] = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <xdr:twoCellAnchor>
    <xdr:from><xdr:col>{col_zero_based}</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>{row_zero_based}</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from>
    <xdr:to><xdr:col>{col_zero_based + 1}</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>{row_zero_based + 1}</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:to>
    <xdr:oleObj progId="Package" r:id="rIdEmbedded1"/>
    <xdr:clientData/>
  </xdr:twoCellAnchor>
</xdr:wsDr>""".encode("utf-8")
    entries["xl/drawings/_rels/drawing1.xml.rels"] = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rIdEmbedded1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject" Target="../embeddings/{filename}"/>
</Relationships>""".encode("utf-8")
    entries[f"xl/embeddings/{filename}"] = data
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as target:
        for name, value in entries.items():
            target.writestr(name, value)


def test_parse_current_rules_keeps_17_dimensions_and_splits_content_quality():
    markdown = """# rules\n### 1. 相关性\n| 分数 | 判定标准 |\n| 0 | 完全不相关 |\n| 4 | 完全相关 |\n### 4. 内容质量\n| 分数 | 判定标准 |\n| 0 | 很差 |\n| 4 | 很好 |\n### 17. 事实性问题\n| 分数 | 判定标准 |\n| 0 | 错误 |\n| 4 | 正确 |\n"""
    version = parse_checklist(markdown, category=Category.KNOWLEDGE_QA)
    assert [item.id for item in version.normalized_items] == ["D01", "D04-TYPO", "D04-CONTINUITY", "D17"]
    assert version.normalized_items[-1].fact_check_policy.value == "required"
    assert version.normalized_items[0].score_rules[0] == "完全不相关"


def test_xlsx_import_preserves_order_and_empty_answer(tmp_path):
    path = tmp_path / "cases.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "样本"
    sheet.append(["case_id", "category", "query", "answer", "extra"])
    sheet.append(["c1", "知识问答", "问题一", "回答一", "保留"])
    sheet.append(["c2", "文化创作", "问题二", None, "空回答"])
    workbook.save(path)
    dataset = import_xlsx(path)
    assert [case.original_case_id for case in dataset.cases] == ["c1", "c2"]
    assert dataset.cases[1].answer == ""
    assert dataset.cases[1].original_columns["extra"] == "空回答"
    assert dataset.evaluation_mode is EvaluationMode.SINGLE_TURN


def test_multi_turn_xlsx_import_requires_history(tmp_path):
    path = tmp_path / "multi_missing_history.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["case_id", "category", "query", "answer"])
    sheet.append(["c1", "知识问答", "第四轮问题", "第四轮回答"])
    workbook.save(path)

    with pytest.raises(ValueError, match="多轮评测缺少必需列 history"):
        import_xlsx(path, evaluation_mode="multi_turn")


def test_multi_turn_xlsx_import_stores_history_cell(tmp_path):
    path = tmp_path / "multi.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["case_id", "category", "history", "query", "answer"])
    sheet.append(["c1", "知识问答", "用户：前三轮\n助手：前三轮回答", "第四轮问题", "第四轮回答"])
    workbook.save(path)

    dataset = import_xlsx(path, evaluation_mode="multi_turn")

    assert dataset.evaluation_mode is EvaluationMode.MULTI_TURN
    assert dataset.cases[0].history == "用户：前三轮\n助手：前三轮回答"


def test_xlsx_import_uses_sheet_name_in_dataset_id(tmp_path):
    path = tmp_path / "cases.xlsx"
    workbook = Workbook()
    first = workbook.active
    first.title = "知识"
    first.append(["case_id", "category", "query", "answer"])
    first.append(["c1", "知识问答", "问题一", "回答一"])
    second = workbook.create_sheet("文化")
    second.append(["case_id", "category", "query", "answer"])
    second.append(["c2", "文化创作", "问题二", "回答二"])
    workbook.save(path)

    first_dataset = import_xlsx(path, sheet_name="知识")
    second_dataset = import_xlsx(path, sheet_name="文化")

    assert first_dataset.id != second_dataset.id
    assert first_dataset.source_sheet == "知识"
    assert second_dataset.source_sheet == "文化"


def test_xlsx_import_short_rows_return_validation_error_not_index_error(tmp_path):
    path = tmp_path / "short.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["case_id", "category", "query", "answer"])
    sheet.append(["c1", "知识问答"])
    workbook.save(path)

    with pytest.raises(ValueError, match="query 为空"):
        import_xlsx(path)


def test_xlsx_import_binds_embedded_file_to_document_case(tmp_path):
    path = tmp_path / "document_cases.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "样本"
    sheet.append(["case_id", "category", "query", "answer", "files"])
    sheet.append(["doc1", "文档理解", "合同金额是多少", "合同金额为 100 元", ""])
    workbook.save(path)
    _inject_embedded_file(
        path,
        filename="合同.docx",
        data=_docx_bytes("合同金额为 100 元。"),
        row_zero_based=1,
        col_zero_based=4,
    )

    dataset = import_xlsx(path, attachment_dir=tmp_path / "attachments")

    assert dataset.cases[0].category is Category.DOCUMENT_UNDERSTANDING
    assert len(dataset.cases[0].attachments) == 1
    attachment = dataset.cases[0].attachments[0]
    assert attachment.filename == "合同.docx"
    assert attachment.anchor_cell == "E2"
    assert (tmp_path / "attachments" / dataset.id).exists()


def test_parse_checklist_rejects_duplicate_dimension_ids():
    markdown = """# rules
### 5. 第一项
| 0 | 差 |
| 4 | 好 |
### 5. 第二项
| 0 | 差 |
| 4 | 好 |
"""
    with pytest.raises(ValueError, match="重复"):
        parse_checklist(markdown, category=Category.KNOWLEDGE_QA)


def test_export_has_blank_human_score_and_formula_safe_text(tmp_path):
    case = __import__("app.domain.models", fromlist=["CaseSnapshot"]).CaseSnapshot(
        dataset_id="d", source_sheet="Sheet1", source_row=2, original_case_id="c1", category=Category.KNOWLEDGE_QA,
        query="q", answer="=not a formula", evaluation_as_of=date.today(), original_columns={"query": "=not a formula"}, content_hash="h",
    )
    dataset = Dataset(id="d", filename="cases.xlsx", source_sheet="Sheet1", cases=[case], headers=["query"])
    run = Run(id="run1", dataset_id="d", checklist_version_ids={}, config=RunConfig(), status=RunStatus.COMPLETED, case_results=[CaseResult(run_id="run1", case_snapshot_id=case.id, checklist_version_id="c", execution_status=ExecutionStatus.SUCCESS)])
    output = export_run(run, dataset, tmp_path / "out.xlsx")
    workbook = load_workbook(output, data_only=False)
    sheet = workbook["评测结果"]
    human_column = 1 + MAIN_COLUMNS.index("人工仲裁_最终分数") + 1
    assert sheet.cell(2, human_column).value is None
    assert str(sheet.cell(2, 1).value).startswith("'")
