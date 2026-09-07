from __future__ import annotations

from ..domain.models import ChecklistItem, Finding, ItemResult, ItemStatus, PendingConcern


class DemoProvider:
    """无外部依赖的模拟 Provider，用于先验证流程和边界。"""

    async def evaluate_executor(self, *, run_case_id: str, answer: str, checklist: list[ChecklistItem], stage_attempt_id: str, pending: bool = False, **kwargs) -> list[ItemResult]:
        results: list[ItemResult] = []
        for item in checklist:
            if pending and item.id == "D17":
                results.append(ItemResult(
                    run_case_id=run_case_id,
                    stage_attempt_id=stage_attempt_id,
                    role="executor",
                    checklist_id=item.id,
                    status=ItemStatus.NEEDS_VERIFICATION,
                    rationale="模拟搜索不可用，事实性判断保留待核验。",
                    pending_concerns=[PendingConcern(checklist_id=item.id, description="需要外部证据确认事实陈述。", reason="demo_pending")],
                ))
                continue
            if not answer.strip() and item.id == "D11":
                finding = Finding(
                    role="executor",
                    checklist_id=item.id,
                    label=item.label,
                    score=0,
                    summary="回答为空，未完成用户要求。",
                    query_requirement="需要对用户问题给出回答",
                    explanation="输入行存在 query 但 answer 为空，属于未交付，而不是导入失败。",
                    score_rule_basis=item.score_rules.get(0, ""),
                )
                results.append(ItemResult(
                    run_case_id=run_case_id,
                    stage_attempt_id=stage_attempt_id,
                    role="executor",
                    checklist_id=item.id,
                    status=ItemStatus.PROBLEM,
                    score=0,
                    findings=[finding],
                    rationale="空回答按需求闭环识别为问题。",
                ))
            else:
                results.append(ItemResult(
                    run_case_id=run_case_id,
                    stage_attempt_id=stage_attempt_id,
                    role="executor",
                    checklist_id=item.id,
                    status=ItemStatus.PASS,
                    score=4,
                    rationale="模拟 Provider 未发现问题。",
                ))
        return results

    async def evaluate_finder(self, *, run_case_id: str, executor_items: list[ItemResult], checklist: list[ChecklistItem], stage_attempt_id: str, fail: bool = False, **kwargs) -> list[ItemResult]:
        if fail:
            raise RuntimeError("模拟找错者失败")
        # 补查必须覆盖所有项；默认不产生新问题。
        return [ItemResult(
            run_case_id=run_case_id,
            stage_attempt_id=stage_attempt_id,
            role="finder",
            checklist_id=item.id,
            status=ItemStatus.PASS,
            score=4,
            rationale="模拟补查未发现执行者遗漏。",
        ) for item in checklist if item.enabled]
