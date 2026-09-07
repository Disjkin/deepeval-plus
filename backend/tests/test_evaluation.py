import asyncio
from datetime import date

from app.domain.models import CaseSnapshot, Category, ChecklistItem, ChecklistVersion, Run, RunConfig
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

