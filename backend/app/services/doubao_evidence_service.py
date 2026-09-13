from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

from ..domain.models import CaseSnapshot, Evidence, RunConfig, new_id
from ..providers.volcengine_search import VolcengineSearchError, VolcengineWebSearchProvider
from .evidence_service import _parse_datetime


class DoubaoEvidenceService:
    def __init__(self, provider: VolcengineWebSearchProvider, *, max_results: int = 5, max_search_requests: int = 100, max_content_requests: int = 300):
        self.provider = provider
        self.max_results = max_results
        self.max_search_requests = max_search_requests
        self.max_content_requests = max_content_requests

    @classmethod
    def from_config(cls, config: RunConfig, api_key: str) -> "DoubaoEvidenceService":
        return cls(
            VolcengineWebSearchProvider(
                base_url=config.doubao_search_base_url,
                api_key=api_key,
                timeout_seconds=config.doubao_search_timeout_seconds,
            ),
            max_results=config.doubao_search_max_results,
            max_search_requests=config.max_search_requests,
            max_content_requests=config.max_content_requests,
        )

    async def collect(self, *, run_id: str, case: CaseSnapshot, claims: list[dict[str, Any]] | None = None, search_hints: list[str] | None = None) -> tuple[list[Evidence], list[dict[str, Any]], dict[str, Any]]:
        claim_payload = claims or [{
            "claim_id": f"claim_{case.id}",
            "statement": case.answer[:12000],
            "context": case.query[:4000],
            "target_time": case.evaluation_as_of.isoformat(),
        }]
        if not case.answer.strip() and not claims:
            return [], [{"claim_id": f"claim_{case.id}", "reason": "answer 为空，没有可搜索的事实陈述。"}], {"provider": "doubao_web_search"}
        evidence: list[Evidence] = []
        unresolved: list[dict[str, Any]] = []
        search_log: list[dict[str, Any]] = []
        search_requests = 0
        content_requests = 0
        for claim in claim_payload:
            if search_requests >= self.max_search_requests:
                unresolved.append({"claim_id": claim.get("claim_id", "unknown"), "reason": "已达到本次运行的搜索请求预算。"})
                continue
            query = (search_hints or [claim.get("statement", case.query)])[0]
            try:
                search_requests += 1
                hits = await self.provider.search(query, count=self.max_results)
            except VolcengineSearchError as exc:
                unresolved.append({"claim_id": claim.get("claim_id", "unknown"), "reason": str(exc)})
                continue
            found = False
            for hit in hits[: self.max_results]:
                content = hit.get("content") or hit.get("snippet", "")
                fetch_status = "success" if len(content) >= 120 else "unavailable"
                if len(content) < 120:
                    if content_requests >= self.max_content_requests:
                        fetch_status = "budget_exhausted"
                    else:
                        content_requests += 1
                        content, fetch_status = await self.provider.fetch_content(hit["url"])
                if fetch_status != "success" or len(content) < 80:
                    continue
                evidence.append(Evidence(
                    id=new_id("evidence"),
                    run_id=run_id,
                    source_type="web",
                    url=hit["url"],
                    title=hit.get("title", ""),
                    excerpt=content[:1200],
                    content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
                    published_at=_parse_datetime(hit.get("published_at")),
                    fetched_at=datetime.now(timezone.utc),
                    query_text=query,
                    target_time=case.evaluation_as_of.isoformat(),
                    retrieval_status="success",
                    provenance={"provider": "doubao_web_search", "search_result": hit.get("raw", {})},
                ))
                found = True
                break
            search_log.append({"claim_id": claim.get("claim_id"), "query": query, "result_count": len(hits), "source_found": found})
            if not found:
                unresolved.append({"claim_id": claim.get("claim_id", "unknown"), "reason": "搜索结果没有取得可引用的来源正文。", "attempted_queries": [query]})
        return evidence, unresolved, {"provider": "doubao_web_search", "search_log": search_log, "usage": {"search_requests": search_requests, "content_requests": content_requests}}
