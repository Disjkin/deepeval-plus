import asyncio
from datetime import date

from app.domain.models import CaseSnapshot, Category, ChecklistItem, ChecklistVersion, Run, RunConfig, ItemResult, ItemStatus
from app.services.evaluation import EvaluationRunner


def version(category=Category.KNOWLEDGE_QA):
    return ChecklistVersion(category=category, source_filename="fixture.md", source_markdown="fixture", content_hash="h", normalized_items=[
        ChecklistItem(id="D11", dimension="11", label="需求闭环", criterion="", score_rules={i: str(i) for i in range(5)}),
        ChecklistItem(id="D17", dimension="17", label="事实性问题", criterion="", score_rules={i: str(i) for i in range(5)}),
    ])


def case(answer="answer"):
    return CaseSnapshot(dataset_id="d", source_sheet="s", source_row=2, original_case_id="c", category=Category.KNOWLEDGE_QA, query="q", answer=answer, evaluation_as_of=date.today(), content_hash="h")


def test_demo_runner_supports_pending_and_finder_failure():
    for provider, expected in [("demo_pending", "有待核验"), ("demo_finder_failure", "部分失败")]:
        run = Run(id="r", dataset_id="d", checklist_version_ids={Category.KNOWLEDGE_QA: "cv"}, config=RunConfig(provider=provider))
        result = asyncio.run(EvaluationRunner().run(run, [case()], {Category.KNOWLEDGE_QA: version()}))
        assert result.case_results[0].execution_status.value == expected


def test_finder_validation_failure_marks_case_partial_and_reports_errors():
    class InvalidFinderProvider:
        async def evaluate_executor(self, **kwargs):
            return [
                ItemResult(
                    run_case_id=kwargs["run_case_id"],
                    stage_attempt_id=kwargs["stage_attempt_id"],
                    role="executor",
                    checklist_id=item.id,
                    status=ItemStatus.PASS,
                    score=4,
                )
                for item in kwargs["checklist"]
            ]

        async def evaluate_finder(self, **kwargs):
            items = []
            for item in kwargs["checklist"]:
                score = None if item.id == "D11" else 4
                items.append(ItemResult(
                    run_case_id=kwargs["run_case_id"],
                    stage_attempt_id=kwargs["stage_attempt_id"],
                    role="finder",
                    checklist_id=item.id,
                    status=ItemStatus.PASS,
                    score=score,
                ))
            return items

    run = Run(id="r", dataset_id="d", checklist_version_ids={Category.KNOWLEDGE_QA: "cv"}, config=RunConfig())
    result = asyncio.run(EvaluationRunner(provider=InvalidFinderProvider()).run(run, [case()], {Category.KNOWLEDGE_QA: version()}))
    case_result = result.case_results[0]
    assert case_result.execution_status.value == "部分失败"
    assert case_result.finder_score_state.value == "failed"
    assert any("pass 必须为 4 分" in error for error in case_result.errors)


def test_runner_passes_history_to_executor_and_finder():
    class HistoryProvider:
        def __init__(self):
            self.executor_history = None
            self.finder_history = None

        async def evaluate_executor(self, **kwargs):
            self.executor_history = kwargs.get("history")
            return [
                ItemResult(
                    run_case_id=kwargs["run_case_id"],
                    stage_attempt_id=kwargs["stage_attempt_id"],
                    role="executor",
                    checklist_id=item.id,
                    status=ItemStatus.PASS,
                    score=4,
                )
                for item in kwargs["checklist"]
            ]

        async def evaluate_finder(self, **kwargs):
            self.finder_history = kwargs.get("history")
            return [
                ItemResult(
                    run_case_id=kwargs["run_case_id"],
                    stage_attempt_id=kwargs["stage_attempt_id"],
                    role="finder",
                    checklist_id=item.id,
                    status=ItemStatus.PASS,
                    score=4,
                )
                for item in kwargs["checklist"]
            ]

    provider = HistoryProvider()
    history_case = case()
    history_case.history = "用户：前三轮\n助手：前三轮回答"
    run = Run(id="r", dataset_id="d", checklist_version_ids={Category.KNOWLEDGE_QA: "cv"}, config=RunConfig())

    asyncio.run(EvaluationRunner(provider=provider).run(run, [history_case], {Category.KNOWLEDGE_QA: version()}))

    assert provider.executor_history == history_case.history
    assert provider.finder_history == history_case.history


def test_cancelling_runner_cancels_in_flight_case_tasks():
    class SlowProvider:
        def __init__(self):
            self.cancelled = asyncio.Event()

        async def evaluate_executor(self, **kwargs):
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                self.cancelled.set()
                raise

    async def run_and_cancel():
        provider = SlowProvider()
        run = Run(id="r", dataset_id="d", checklist_version_ids={Category.KNOWLEDGE_QA: "cv"}, config=RunConfig(max_concurrency=2))
        task = asyncio.create_task(EvaluationRunner(provider=provider).run(run, [case("a"), case("b")], {Category.KNOWLEDGE_QA: version()}))
        await asyncio.sleep(0)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        await asyncio.wait_for(provider.cancelled.wait(), timeout=1)

    asyncio.run(run_and_cancel())
