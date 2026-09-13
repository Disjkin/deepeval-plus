from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from ..domain.models import CaseResult, CaseSnapshot, Dataset, Evidence, RoleResult, Run
from ..domain.scoring import attach_evidence_to_findings, deduplicate_findings, enrich_findings_with_rationale


MAIN_COLUMNS = [
    "执行者_分数", "执行者_有问题的checklist", "执行者_理由备注", "执行者_评分状态",
    "找错者_建议分数", "找错者_新增问题checklist", "找错者_理由备注", "找错者_评分状态",
    "人工仲裁_最终分数", "人工仲裁_备注", "运行状态", "错误备注",
]


def _safe_text(value: Any) -> Any:
    if value is None:
        return None
    text = str(value)
    if text.startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def _findings_text(findings, evidence_by_id: dict[str, Evidence]) -> str:
    if not findings:
        return "无"
    blocks: list[str] = []
    for index, finding in enumerate(findings, start=1):
        sources = []
        for evidence_id in finding.evidence_ids:
            evidence = evidence_by_id.get(evidence_id)
            if evidence and evidence.url and evidence.url.startswith(("http://", "https://")):
                sources.append(evidence.url)
            elif evidence and evidence.source_type == "document":
                sources.append(evidence.title)
        source = "\n核查来源: " + "；".join(dict.fromkeys(sources)) if sources else ""
        blocks.append(f"[问题 {index}] {finding.checklist_id} {finding.label}（{finding.score} 分）\n{finding.summary}\n理由：{finding.explanation}{source}")
    return "\n\n".join(blocks)


def _export_findings(role_result: RoleResult | None, evidence=()) -> list:
    if role_result is None:
        return []
    findings = enrich_findings_with_rationale(role_result.items, role_result.findings)
    return attach_evidence_to_findings(findings, list(evidence))


def _case_findings(result: CaseResult) -> tuple[list, list]:
    executor_findings = _export_findings(result.executor, result.evidence)
    finder_findings = _export_findings(result.finder, result.evidence)
    if executor_findings and finder_findings:
        finder_findings, _ = deduplicate_findings(executor_findings, finder_findings)
    return executor_findings, finder_findings


def export_run(run: Run, dataset: Dataset, output_path: str | Path, *, evidence: Iterable[Evidence] = ()) -> Path:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    evidence_by_id = {item.id: item for item in evidence}
    by_case = {result.case_snapshot_id: result for result in run.case_results}
    cases_by_id = {case.id: case for case in dataset.cases}
    workbook = Workbook()
    main = workbook.active
    main.title = "评测结果"
    original_headers = list(dataset.headers)
    for cell_index, header in enumerate(original_headers + MAIN_COLUMNS, start=1):
        cell = main.cell(1, cell_index, _safe_text(header))
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F4E78")
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    for row_index, case in enumerate(dataset.cases, start=2):
        result = by_case.get(case.id)
        row_values = [_safe_text(case.original_columns.get(header, "")) for header in original_headers]
        if result is None:
            appended = [None] * len(MAIN_COLUMNS)
        else:
            executor = result.executor
            finder = result.finder
            executor_findings, finder_findings = _case_findings(result)
            appended = [
                executor.score if executor else None,
                "\n".join(f"{f.checklist_id} {f.label}" for f in executor_findings) or ("" if executor is None else "无"),
                _findings_text(executor_findings, evidence_by_id) if executor else "",
                executor.score_state.value if executor else "未执行",
                result.finder_suggested_score,
                "\n".join(f"{f.checklist_id} {f.label}" for f in finder_findings) or ("" if finder is None else "无"),
                _findings_text(finder_findings, evidence_by_id) if finder else "",
                finder.score_state.value if finder else "未执行",
                None, None,
                result.execution_status.value,
                "；".join(result.errors),
            ]
        for column_index, value in enumerate(row_values + appended, start=1):
            cell = main.cell(row_index, column_index, _safe_text(value) if not isinstance(value, (int, float)) else value)
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    main.freeze_panes = "A2"
    main.auto_filter.ref = main.dimensions
    human_score_column = len(original_headers) + MAIN_COLUMNS.index("人工仲裁_最终分数") + 1
    validation = DataValidation(type="whole", operator="between", formula1="0", formula2="4", allow_blank=True)
    validation.error = "人工仲裁分数必须是空白或 0～4 的整数。"
    validation.errorTitle = "非法人工分数"
    main.add_data_validation(validation)
    validation.add(f"{main.cell(2, human_score_column).coordinate}:{main.cell(max(2, len(dataset.cases) + 1), human_score_column).coordinate}")
    main.conditional_formatting.add(f"A2:A{len(dataset.cases)+1}", CellIsRule(operator="lessThanOrEqual", formula=["1"], fill=PatternFill("solid", fgColor="F4CCCC")))
    main.conditional_formatting.add(f"A2:A{len(dataset.cases)+1}", CellIsRule(operator="greaterThanOrEqual", formula=["2"], fill=PatternFill("solid", fgColor="D9EAD3")))

    details = workbook.create_sheet("检查项明细")
    details_headers = ["case_id", "角色", "checklist_id", "状态", "分数", "理由", "待核验"]
    details.append(details_headers)
    for result in run.case_results:
        case = cases_by_id.get(result.case_snapshot_id)
        for role_result in [result.executor, result.finder]:
            if not role_result:
                continue
            for item in role_result.items:
                details.append([case.original_case_id if case else result.case_snapshot_id, role_result.role, item.checklist_id, item.status.value, item.score, item.rationale, "\n".join(c.description for c in item.pending_concerns)])

    problems = workbook.create_sheet("问题明细")
    problems.append(["case_id", "角色", "问题ID", "checklist_id", "标签", "分数", "答案原文", "理由", "证据ID", "来源URL"])
    for result in run.case_results:
        case = cases_by_id.get(result.case_snapshot_id)
        executor_findings, finder_findings = _case_findings(result)
        for role_result, findings in [(result.executor, executor_findings), (result.finder, finder_findings)]:
            if not role_result:
                continue
            for finding in findings:
                sources = [
                    evidence_by_id[eid].url or evidence_by_id[eid].title
                    for eid in finding.evidence_ids
                    if eid in evidence_by_id
                ]
                problems.append([case.original_case_id if case else result.case_snapshot_id, role_result.role, finding.id, finding.checklist_id, finding.label, finding.score, finding.answer_quote, finding.explanation, "\n".join(finding.evidence_ids), "\n".join(sources)])

    evidence_sheet = workbook.create_sheet("事实核验明细")
    evidence_sheet.append(["证据ID", "运行ID", "来源类型", "标题", "URL", "摘录", "获取状态", "查询词", "角色判断"])
    for item in evidence_by_id.values():
        evidence_sheet.append([item.id, item.run_id, item.source_type, item.title, item.url, item.excerpt, item.retrieval_status, item.query_text, ""])
        if item.url and item.url.startswith(("http://", "https://")):
            cell = evidence_sheet.cell(evidence_sheet.max_row, 5)
            cell.hyperlink = item.url
            cell.style = "Hyperlink"

    info = workbook.create_sheet("运行信息")
    info.append(["字段", "值"])
    info.append(["运行ID", run.id])
    info.append(["状态", run.status.value])
    info.append(["创建时间", run.created_at.isoformat()])
    info.append(["评分公式", "适用检查项的已知分数取最低分；0/1 为 badcase，2/3/4 为可用。"])
    info.append(["人工仲裁", "人工仲裁_最终分数初始为空，模型不得写入。"])
    for sheet in workbook.worksheets:
        for column in sheet.columns:
            letter = column[0].column_letter
            max_len = min(60, max(12, max((len(str(cell.value or "")) for cell in column), default=0) + 2))
            sheet.column_dimensions[letter].width = max_len
        for row in sheet.iter_rows():
            for cell in row:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
        sheet.freeze_panes = "A2"
        if sheet.max_row and sheet.max_column:
            sheet.auto_filter.ref = sheet.dimensions
    workbook.save(output_path)
    return output_path
