from __future__ import annotations

import asyncio
import inspect
from datetime import datetime, timezone
from collections.abc import Awaitable, Callable

from ..domain.models import CaseResult, Category, ChecklistVersion, ExecutionStatus, Run, RunStatus, ScoreState
from ..domain.scoring import aggregate_finder, aggregate_role_result
from ..providers.browser_agent_client import BrowserAgentError
from ..providers.demo import DemoProvider
from .evidence_service import BrowserAgentEvidenceService
from .doubao_evidence_service import DoubaoEvidenceService
from .document_evidence_service import DocumentEvidenceService


def _error_text(stage: str, exc: Exception) -> str:
    detail = str(exc).strip() or repr(exc)
    return f"{stage}: {type(exc).__name__}: {detail}"


class EvaluationRunner:
    def __init__(self, provider: DemoProvider | None = None, evidence_service: BrowserAgentEvidenceService | DoubaoEvidenceService | None = None, document_evidence_service: DocumentEvidenceService | None = None):
        self.provider = provider or DemoProvider()
        self.evidence_service = evidence_service
        self.document_evidence_service = document_evidence_service

    async def run(
        self,
        run: Run,
        cases: list,
        checklists: dict[Category, ChecklistVersion],
        on_case_complete: Callable[[CaseResult, int, int], Awaitable[None] | None] | None = None,
    ) -> Run:
        run.status = RunStatus.RUNNING
        run.started_at = datetime.now(timezone.utc)
        semaphore = asyncio.Semaphore(run.config.max_concurrency)

        async def one(case):
            async with semaphore:
                checklist_version = checklists[case.category]
                return await self._run_case(run, case, checklist_version)

        tasks = [asyncio.create_task(one(case)) for case in cases]
        completed_by_case: dict[str, CaseResult] = {}
        def cancel_pending_tasks() -> None:
            for pending_task in tasks:
                if not pending_task.done():
                    pending_task.cancel()

        try:
            for completed_count, task in enumerate(asyncio.as_completed(tasks), start=1):
                result = await task
                completed_by_case[result.case_snapshot_id] = result
                # 保持原始数据顺序，同时让调用方可在每条 case 完成后持久化进度。
                run.case_results = [completed_by_case[case.id] for case in cases if case.id in completed_by_case]
                if on_case_complete:
                    callback_result = on_case_complete(result, completed_count, len(cases))
                    if inspect.isawaitable(callback_result):
                        await callback_result
        except asyncio.CancelledError:
            cancel_pending_tasks()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
        except Exception:
            cancel_pending_tasks()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
        run.finished_at = datetime.now(timezone.utc)
        if any(result.execution_status is ExecutionStatus.FAILURE for result in run.case_results):
            run.status = RunStatus.COMPLETED_WITH_WARNINGS if any(result.executor for result in run.case_results) else RunStatus.FAILED
        elif any(result.execution_status is not ExecutionStatus.SUCCESS for result in run.case_results):
            run.status = RunStatus.COMPLETED_WITH_WARNINGS
        else:
            run.status = RunStatus.COMPLETED
        return run

    async def _run_case(self, run: Run, case, checklist_version: ChecklistVersion) -> CaseResult:
        checklist = [item for item in checklist_version.normalized_items if item.enabled]
        evidence = []
        evidence_errors: list[str] = []
        evidence_pending = False
        precheck_claims = None
        precheck = getattr(self.provider, "precheck", None)
        if run.config.search_enabled and case.category is not Category.DOCUMENT_UNDERSTANDING and precheck:
            try:
                precheck_claims = await precheck(query=case.query, answer=case.answer, target_time=case.evaluation_as_of.isoformat(), history=case.history)
            except Exception as exc:
                evidence_pending = True
                evidence_errors.append(f"precheck: {exc}")
        if case.category is Category.DOCUMENT_UNDERSTANDING:
            evidence_service = self.document_evidence_service or DocumentEvidenceService(ocr_base_url="", ocr_api_key=None)
            try:
                evidence, unresolved, _remote = await evidence_service.collect(run_id=run.id, case=case)
                evidence_pending = bool(unresolved)
            except Exception as exc:
                evidence_pending = True
                evidence_errors.append(f"document_evidence: {exc}")
        elif run.config.search_enabled:
            if self.evidence_service:
                evidence_service = self.evidence_service
            else:
                evidence_service = BrowserAgentEvidenceService.from_config(run.config)
            try:
                evidence, unresolved, _remote = await evidence_service.collect(run_id=run.id, case=case, claims=precheck_claims)
                evidence_pending = bool(unresolved)
            except BrowserAgentError as exc:
                evidence_pending = True
                evidence_errors.append(f"browser_agent[{exc.code}]: {exc}")
            except Exception as exc:
                evidence_pending = True
                evidence_errors.append(f"browser_agent: {exc}")
        executor_attempt = f"attempt_executor_{case.id}"
        try:
            executor_items = await self.provider.evaluate_executor(
                run_case_id=case.id,
                answer=case.answer,
                checklist=checklist,
                stage_attempt_id=executor_attempt,
                pending=run.config.provider == "demo_pending" or evidence_pending,
                query=case.query,
                history=case.history,
                reference_material=case.reference_material,
                evidence=evidence,
            )
            executor = aggregate_role_result(role="executor", stage_attempt_id=executor_attempt, items=executor_items, checklist=checklist)
        except Exception as exc:  # 单 case 失败不阻塞其余 case
            return CaseResult(
                run_id=run.id,
                case_snapshot_id=case.id,
                checklist_version_id=checklist_version.id,
                evidence=evidence,
                execution_status=ExecutionStatus.FAILURE,
                errors=[*evidence_errors, _error_text("executor", exc)],
            )
        if executor.score_state is ScoreState.FAILED:
            return CaseResult(
                run_id=run.id,
                case_snapshot_id=case.id,
                checklist_version_id=checklist_version.id,
                executor=executor,
                evidence=evidence,
                execution_status=ExecutionStatus.FAILURE,
                errors=[*evidence_errors, *executor.errors],
            )

        finder_attempt = f"attempt_finder_{case.id}"
        finder = None
        errors: list[str] = []
        try:
            finder_items = await self.provider.evaluate_finder(
                run_case_id=case.id,
                executor_items=executor.items,
                checklist=checklist,
                stage_attempt_id=finder_attempt,
                fail=run.config.provider == "demo_finder_failure",
                query=case.query,
                answer=case.answer,
                history=case.history,
                reference_material=case.reference_material,
                evidence=evidence,
            )
            finder = aggregate_role_result(role="finder", stage_attempt_id=finder_attempt, items=finder_items, checklist=checklist)
        except Exception as exc:
            errors.append(_error_text("finder", exc))
        new_min, state, suggested, added_findings, pending = aggregate_finder(executor=executor, finder=finder, stage_attempt_id=finder_attempt)
        if finder is not None:
            # 导出和后续统计只暴露去重后的新增问题；原始尝试仍由阶段记录保留（M5 接入完整 attempt 表）。
            finder = finder.model_copy(update={"findings": added_findings})
        finder_errors = finder.errors if finder is not None else []
        if finder is None:
            status = ExecutionStatus.PARTIAL_FAILURE
        elif state is ScoreState.FAILED:
            status = ExecutionStatus.PARTIAL_FAILURE
        elif state in {ScoreState.PENDING, ScoreState.PROVISIONAL}:
            status = ExecutionStatus.WITH_PENDING
        else:
            status = ExecutionStatus.SUCCESS
        return CaseResult(
            run_id=run.id,
            case_snapshot_id=case.id,
            checklist_version_id=checklist_version.id,
            executor=executor,
            finder=finder,
            finder_new_issue_min_score=new_min,
            finder_suggested_score=suggested,
            finder_score_state=state,
            evidence=evidence,
            execution_status=status,
            errors=[*evidence_errors, *errors, *finder_errors],
        )
