import asyncio
from datetime import date

from app.domain.models import CaseSnapshot, Category
from app.services.doubao_evidence_service import DoubaoEvidenceService


def test_doubao_evidence_respects_search_budget():
    class FakeProvider:
        def __init__(self):
            self.search_count = 0

        async def search(self, query, *, count=5):
            self.search_count += 1
            return []

        async def fetch_content(self, url):
            raise AssertionError("fetch_content should not be called")

    provider = FakeProvider()
    service = DoubaoEvidenceService(provider, max_search_requests=1, max_content_requests=1)
    case = CaseSnapshot(
        dataset_id="d",
        source_sheet="s",
        source_row=2,
        original_case_id="c",
        category=Category.KNOWLEDGE_QA,
        query="q",
        answer="a",
        evaluation_as_of=date.today(),
        content_hash="h",
    )

    _evidence, unresolved, remote = asyncio.run(service.collect(
        run_id="r",
        case=case,
        claims=[
            {"claim_id": "c1", "statement": "one"},
            {"claim_id": "c2", "statement": "two"},
        ],
    ))

    assert provider.search_count == 1
    assert remote["usage"]["search_requests"] == 1
    assert any("搜索请求预算" in item["reason"] for item in unresolved)
