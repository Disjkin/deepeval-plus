import asyncio
from datetime import date

import httpx

from app.domain.models import CaseSnapshot, Category, ChecklistItem, ChecklistVersion, Run, RunConfig
from app.providers.browser_agent_client import BrowserAgentClient, BrowserAgentError
from app.services.evidence_service import BrowserAgentEvidenceService
from app.services.evaluation import EvaluationRunner


def _checklist():
    return ChecklistVersion(category=Category.KNOWLEDGE_QA, source_filename="fixture.md", source_markdown="fixture", content_hash="h", normalized_items=[
        ChecklistItem(id="D11", dimension="11", label="需求闭环", criterion="", score_rules={i: str(i) for i in range(5)}),
        ChecklistItem(id="D17", dimension="17", label="事实性问题", criterion="", score_rules={i: str(i) for i in range(5)}),
    ])


def _case():
    return CaseSnapshot(dataset_id="d", source_sheet="s", source_row=2, original_case_id="c", category=Category.KNOWLEDGE_QA, query="事件发生时间", answer="事件发生在 2020 年。", evaluation_as_of=date.today(), content_hash="h")


def test_evaluation_runner_automatically_submits_and_maps_browser_evidence():
    async def handler(request: httpx.Request):
        if request.method == "POST" and request.url.path == "/v1/research-tasks":
            return httpx.Response(200, json={"task_id": "task_remote_1", "status": "queued"})
        if request.method == "GET" and request.url.path.endswith("/result"):
            return httpx.Response(200, json={
                "task_id": "task_remote_1", "result_revision": 1, "status": "completed", "is_terminal": True, "is_partial": False,
                "completed_claim_ids": ["claim_c"], "unresolved_claims": [], "sources": [{
                    "source_id": "source_1", "claim_ids": ["claim_c"], "discovered_url": "https://example.com/search", "url": "https://example.com/fact",
                    "title": "事实来源", "excerpt": "正文摘录", "content_hash": "hash", "fetch_status": "success", "fetched_at": "2026-09-06T00:00:00+00:00",
                    "provenance": {"query": "事件发生时间"},
                }], "search_log": [], "usage": {}, "errors": [],
            })
        if request.method == "GET":
            return httpx.Response(200, json={"task_id": "task_remote_1", "status": "completed"})
        return httpx.Response(404)

    client = BrowserAgentClient(base_url="http://agent.test", poll_interval_seconds=0, transport=httpx.MockTransport(handler))
    runner = EvaluationRunner(evidence_service=BrowserAgentEvidenceService(client))
    run = Run(id="run_1", dataset_id="d", checklist_version_ids={Category.KNOWLEDGE_QA: "cv"}, config=RunConfig(search_enabled=True))
    result = asyncio.run(runner.run(run, [_case()], {Category.KNOWLEDGE_QA: _checklist()}))
    case_result = result.case_results[0]
    assert case_result.execution_status.value == "成功"
    assert len(case_result.evidence) == 1
    assert case_result.evidence[0].url == "https://example.com/fact"
    assert case_result.evidence[0].provenance["agent_task_id"] == "task_remote_1"


def test_browser_agent_failure_becomes_pending_not_answer_error():
    async def handler(request: httpx.Request):
        return httpx.Response(503, json={"detail": {"code": "REMOTE_DOWN", "message": "temporarily unavailable"}})

    client = BrowserAgentClient(base_url="http://agent.test", poll_interval_seconds=0, transport=httpx.MockTransport(handler))
    runner = EvaluationRunner(evidence_service=BrowserAgentEvidenceService(client))
    run = Run(id="run_2", dataset_id="d", checklist_version_ids={Category.KNOWLEDGE_QA: "cv"}, config=RunConfig(search_enabled=True))
    result = asyncio.run(runner.run(run, [_case()], {Category.KNOWLEDGE_QA: _checklist()}))
    case_result = result.case_results[0]
    assert case_result.execution_status.value == "有待核验"
    assert case_result.executor.score_state.value == "provisional"
    assert any("REMOTE_DOWN" in error for error in case_result.errors)


def test_browser_agent_polling_has_local_timeout():
    async def handler(request: httpx.Request):
        if request.method == "POST":
            return httpx.Response(200, json={"task_id": "task_remote_1", "status": "running"})
        return httpx.Response(200, json={"task_id": "task_remote_1", "status": "running"})

    async def run():
        client = BrowserAgentClient(
            base_url="http://agent.test",
            timeout_seconds=0.001,
            poll_interval_seconds=0.0001,
            transport=httpx.MockTransport(handler),
        )
        try:
            await client.research({"budget": {"wall_timeout_seconds": 0.001}})
        except BrowserAgentError as exc:
            assert exc.code == "POLL_TIMEOUT"
        else:
            raise AssertionError("polling should time out locally")

    asyncio.run(run())
