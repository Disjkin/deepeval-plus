from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from ..domain.models import CaseSnapshot, Evidence, RunConfig, new_id
from ..providers.browser_agent_client import BrowserAgentClient


class BrowserAgentEvidenceService:
    def __init__(self, client: BrowserAgentClient):
        self.client = client
        self.max_search_requests = 100
        self.max_content_requests = 300

    @classmethod
    def from_config(cls, config: RunConfig) -> "BrowserAgentEvidenceService":
        service = cls(BrowserAgentClient(
            base_url=config.browser_agent_base_url,
            profile_id=config.browser_agent_profile_id,
            timeout_seconds=config.browser_agent_timeout_seconds,
            poll_interval_seconds=config.browser_agent_poll_interval_seconds,
        ))
        service.max_search_requests = config.max_search_requests
        service.max_content_requests = config.max_content_requests
        return service

    async def collect(self, *, run_id: str, case: CaseSnapshot, phase: str = "initial_evidence", claims: list[dict[str, Any]] | None = None, search_hints: list[str] | None = None) -> tuple[list[Evidence], list[dict[str, Any]], dict[str, Any]]:
        if not case.answer.strip() and not claims:
            return [], [{"claim_id": f"claim_{case.id}", "reason": "answer 为空，没有可提交给 Browser Agent 的事实陈述。"}], {}
        claim_payload = claims or [{"claim_id": f"claim_{case.id}", "statement": case.answer[:12000], "context": case.query[:4000], "target_time": case.evaluation_as_of.isoformat()}]
        request = {
            "client_request_id": f"{run_id}:{case.id}:{phase}",
            "correlation": {"run_id": run_id, "case_id": case.id, "phase": phase},
            "claims": claim_payload,
            "search_hints": search_hints or [case.query],
            "preferred_domains": [],
            "profile_id": self.client.profile_id,
            "budget": {
                "max_searches": self.max_search_requests,
                "max_page_reads": self.max_content_requests,
                "max_agent_actions": 12,
                "active_timeout_seconds": 180,
                "human_wait_timeout_seconds": 900,
                "wall_timeout_seconds": 1200,
            },
        }
        remote = await self.client.research(request)
        evidence: list[Evidence] = []
        for source in remote.get("sources", []):
            if not source.get("url") or not str(source["url"]).startswith(("http://", "https://")):
                continue
            evidence.append(Evidence(
                id=new_id("evidence"),
                run_id=run_id,
                source_type="web",
                url=source.get("url"),
                title=source.get("title", ""),
                excerpt=source.get("excerpt", ""),
                content_hash=source.get("content_hash", ""),
                published_at=_parse_datetime(source.get("published_at")),
                fetched_at=_parse_datetime(source.get("fetched_at")) or datetime.now(timezone.utc),
                query_text=(source.get("provenance") or {}).get("query"),
                target_time=case.evaluation_as_of.isoformat(),
                retrieval_status="success" if source.get("fetch_status") == "success" else "failed",
                provenance={
                    "agent_task_id": remote.get("task_id"),
                    "agent_source_id": source.get("source_id"),
                    "result_revision": remote.get("result_revision"),
                    "discovered_url": source.get("discovered_url"),
                    "agent_status": remote.get("status"),
                },
            ))
        unresolved = list(remote.get("unresolved_claims", []))
        if remote.get("status") in {"failed", "cancelled", "expired", "interrupted"} and not unresolved:
            unresolved.extend({"claim_id": value.get("claim_id", "unknown"), "reason": f"Browser Agent 任务状态为 {remote.get('status')}，没有足够证据。"} for value in claim_payload)
        return evidence, unresolved, remote


def _parse_datetime(value: str | None):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
