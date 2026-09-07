from datetime import date

from openpyxl import Workbook, load_workbook

from app.domain.models import CaseResult, Category, Dataset, ExecutionStatus, Run, RunConfig, RunStatus
from app.services.checklist_service import parse_checklist
from app.services.export import MAIN_COLUMNS, export_run
from app.services.imports import import_xlsx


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

