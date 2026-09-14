from __future__ import annotations

import json
from typing import Any

from .chat_completions import ChatCompletionsProvider
from .model_base import ModelRequest
from ..domain.models import ChecklistItem, Finding, ItemResult, ItemStatus, PendingConcern
from ..domain.scoring import attach_evidence_to_findings


def _string_list(value: Any, *, field_name: str) -> list[str]:
    if value in (None, ""):
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [str(item) for item in value if item not in (None, "")]
    raise ValueError(f"{field_name} 必须是字符串数组")


class ChatCompletionsEvaluationProvider:
    """将兼容 Chat Completions 的结构化 JSON 转成评测领域对象。"""

    def __init__(self, *, executor: ChatCompletionsProvider, finder: ChatCompletionsProvider, executor_model: str, finder_model: str, precheck: ChatCompletionsProvider | None = None, precheck_model: str | None = None):
        self.executor = executor
        self.finder = finder
        self.executor_model = executor_model
        self.finder_model = finder_model
        self.precheck_provider = precheck
        self.precheck_model = precheck_model

    async def precheck(self, *, query: str, answer: str, target_time: str, history: str | None = None) -> list[dict[str, Any]]:
        if not self.precheck_provider:
            return []
        request = ModelRequest(
            messages=[
                {"role": "system", "content": "你只负责提取需要核验的现实事实陈述，不负责评分。只返回 JSON：{claims:[{claim_id,statement,context,target_time}]}。虚构、比喻和审美判断不要提取。"},
                {"role": "user", "content": json.dumps({"history": history, "query": query, "answer": answer, "target_time": target_time}, ensure_ascii=False)},
            ],
            output_schema_name="precheck_claims",
            generation_options={"temperature": 0, "max_tokens": self.precheck_provider.max_output_tokens},
            timeout_seconds=self.precheck_provider.timeout_seconds,
            trace_id="precheck",
        )
        response = await self.precheck_provider.generate_structured(request)
        for attempt in range(2):
            try:
                return self._claims_from_payload(response.parsed_payload, target_time)
            except ValueError as exc:
                if attempt:
                    raise ValueError(f"轻量预检模型输出结构无效：{exc}") from exc
                response = await self.precheck_provider.repair_structured(request, response, str(exc))

    @staticmethod
    def _claims_from_payload(payload: dict[str, Any] | None, target_time: str) -> list[dict[str, Any]]:
        if not payload or not isinstance(payload.get("claims"), list):
            raise ValueError("缺少 claims 数组")
        claims = []
        for index, value in enumerate(payload["claims"], start=1):
            if not isinstance(value, dict) or not str(value.get("statement", "")).strip():
                continue
            claims.append({
                "claim_id": str(value.get("claim_id") or f"claim-{index}"),
                "statement": str(value["statement"]).strip(),
                "context": value.get("context"),
                "target_time": value.get("target_time") or target_time,
            })
        return claims

    async def evaluate_executor(self, *, run_case_id: str, answer: str, checklist: list[ChecklistItem], stage_attempt_id: str, pending: bool = False, query: str = "", history: str | None = None, reference_material: str | None = None, evidence: list[Any] | None = None, **kwargs) -> list[ItemResult]:
        return await self._evaluate(
            provider=self.executor,
            role="executor",
            run_case_id=run_case_id,
            stage_attempt_id=stage_attempt_id,
            query=query,
            answer=answer,
            history=history,
            checklist=checklist,
            reference_material=reference_material,
            evidence=evidence or [],
            context_note="事实证据不足时使用 needs_verification，不要猜测。" if pending else "",
        )

    async def evaluate_finder(self, *, run_case_id: str, executor_items: list[ItemResult], checklist: list[ChecklistItem], stage_attempt_id: str, fail: bool = False, query: str = "", answer: str = "", history: str | None = None, reference_material: str | None = None, evidence: list[Any] | None = None, **kwargs) -> list[ItemResult]:
        executor_json = [item.model_dump(mode="json") for item in executor_items]
        return await self._evaluate(
            provider=self.finder,
            role="finder",
            run_case_id=run_case_id,
            stage_attempt_id=stage_attempt_id,
            query=query,
            answer=answer,
            history=history,
            checklist=checklist,
            reference_material=reference_material,
            evidence=evidence or [],
            context_note="只能补充当前 checklist 内执行者遗漏的问题；不能覆盖执行者结果。\n执行者结果：" + json.dumps(executor_json, ensure_ascii=False),
        )

    async def _evaluate(self, *, provider, role: str, run_case_id: str, stage_attempt_id: str, query: str, answer: str, history: str | None, checklist: list[ChecklistItem], reference_material: str | None, evidence: list[Any], context_note: str) -> list[ItemResult]:
        item_schema = [{"checklist_id": item.id, "label": item.label, "criterion": item.criterion, "score_rules": item.score_rules} for item in checklist]
        evidence_text = [{"id": item.id, "title": item.title, "url": item.url, "excerpt": item.excerpt} for item in evidence]
        history_instruction = "history 是当前轮之前的对话历史，只用于理解当前 query。只评价当前 answer，不单独评价 history 中的历史回答；只有历史内容影响当前 answer 时，才将上下文继承、指代理解、约束延续或前后一致性问题计入评分。" if history else ""
        prompt = {
            "role": role,
            "history": history,
            "query": query,
            "answer": answer,
            "reference_material": reference_material,
            "checklist": item_schema,
            "evidence": evidence_text,
            "instruction": "只返回 JSON，格式为 {items:[{checklist_id,status,score,rationale,findings,pending_concerns}]}。必须覆盖每个 checklist_id。status 只能是 pass/problem/not_applicable/needs_verification；分数只能是 0/1/2/3/4。status=problem 时 findings 必须至少包含一个对象，并写明 summary、explanation、score；没有问题时只能使用 pass 或 needs_verification。findings.evidence_ids 只能填写给定证据的 ID；凡是由事实、时效、来源或证据冲突导致的问题，都要填写对应 evidence_ids。" + history_instruction + context_note,
        }
        request = ModelRequest(
            messages=[
                {"role": "system", "content": "你是结构化评测模型。严格依据给定 checklist，不改变检查项名称，不编造来源。"},
                {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
            ],
            output_schema_name=f"{role}_evaluation",
            generation_options={"temperature": 0, "max_tokens": provider.max_output_tokens},
            timeout_seconds=provider.timeout_seconds,
            trace_id=stage_attempt_id,
        )
        response = await provider.generate_structured(request)
        for attempt in range(2):
            try:
                results = self._results_from_payload(
                    payload=response.parsed_payload,
                    role=role,
                    run_case_id=run_case_id,
                    stage_attempt_id=stage_attempt_id,
                    checklist=checklist,
                )
                for item in results:
                    item.findings = attach_evidence_to_findings(item.findings, evidence)
                return results
            except (TypeError, ValueError, KeyError) as exc:
                if attempt:
                    raise ValueError(f"{role} 模型输出结构无效：{exc}") from exc
                response = await provider.repair_structured(request, response, str(exc))

    @staticmethod
    def _results_from_payload(*, payload: dict[str, Any] | None, role: str, run_case_id: str, stage_attempt_id: str, checklist: list[ChecklistItem]) -> list[ItemResult]:
        if not payload:
            raise ValueError("模型返回不是可解析 JSON")
        raw_items = payload.get("items")
        if not isinstance(raw_items, list):
            raise ValueError("模型 JSON 缺少 items 数组")
        by_id = {item.id: item for item in checklist}
        result_ids = [str(raw.get("checklist_id", "")) for raw in raw_items if isinstance(raw, dict)]
        if len(result_ids) != len(raw_items):
            raise ValueError("items 必须全部是对象")
        expected_ids = set(by_id)
        if set(result_ids) != expected_ids or len(result_ids) != len(set(result_ids)):
            raise ValueError(f"检查项必须恰好覆盖当前规则：需要 {sorted(expected_ids)}，实际 {sorted(set(result_ids))}")
        results: list[ItemResult] = []
        for raw in raw_items:
            item_id = str(raw.get("checklist_id", ""))
            item = by_id.get(item_id)
            label = item.label if item else item_id
            status = ItemStatus(str(raw.get("status", "needs_verification")))
            raw_findings = raw.get("findings") or []
            if status is not ItemStatus.PROBLEM:
                # pass/N/A/待核验不进入正式问题清单；模型偶尔附带的文字说明不应污染结果。
                raw_findings = []
            elif isinstance(raw_findings, str):
                raw_findings = [{
                    "summary": raw_findings,
                    "explanation": raw_findings,
                    "score": raw.get("score", 0),
                }]
            elif isinstance(raw_findings, list):
                raw_findings = [
                    finding if isinstance(finding, dict)
                    else {
                        "summary": str(finding),
                        "explanation": str(finding),
                        "score": raw.get("score", 0),
                    }
                    if isinstance(finding, str)
                    else finding
                    for finding in raw_findings
                ]
                if any(not isinstance(finding, dict) for finding in raw_findings):
                    raise ValueError(f"{item_id}: findings 必须是对象数组或字符串数组")
            else:
                raise ValueError(f"{item_id}: findings 必须是对象数组或字符串数组")
            if status is ItemStatus.PROBLEM and not raw_findings:
                rationale = str(raw.get("rationale", "")).strip()
                raw_findings = [{
                    "summary": rationale or f"{label} 检测到问题",
                    "explanation": rationale or "模型标记为 problem，但未返回结构化 finding，系统已根据该检查项结果补全。",
                    "score": raw.get("score", 0),
                }]
            findings = [Finding(
                role=role,
                checklist_id=item_id,
                label=label,
                score=int(finding.get("score", raw.get("score", 0))),
                summary=str(finding.get("summary", "")),
                answer_quote=finding.get("answer_quote"),
                location=finding.get("location"),
                query_requirement=finding.get("query_requirement"),
                explanation=str(finding.get("explanation", "")),
                score_rule_basis=str(finding.get("score_rule_basis", (item.score_rules.get(int(finding.get("score", 0)), "") if item else ""))),
                evidence_ids=_string_list(finding.get("evidence_ids"), field_name=f"{item_id}.findings.evidence_ids"),
                claim_ids=_string_list(finding.get("claim_ids"), field_name=f"{item_id}.findings.claim_ids"),
            ) for finding in raw_findings]
            raw_pending = raw.get("pending_concerns") or []
            if status is not ItemStatus.NEEDS_VERIFICATION:
                raw_pending = []
            elif isinstance(raw_pending, str):
                raw_pending = [{"description": raw_pending, "reason": "模型返回了文本形式的待核验说明"}]
            elif isinstance(raw_pending, list):
                raw_pending = [
                    concern if isinstance(concern, dict)
                    else {"description": str(concern), "reason": "模型返回了字符串形式的待核验说明"}
                    for concern in raw_pending
                ]
            else:
                raise ValueError(f"{item_id}: pending_concerns 必须是对象数组或字符串数组")
            pending_concerns = [PendingConcern(checklist_id=item_id, claim_ids=_string_list(concern.get("claim_ids"), field_name=f"{item_id}.pending_concerns.claim_ids"), description=str(concern.get("description", "")), reason=str(concern.get("reason", ""))) for concern in raw_pending]
            score = raw.get("score")
            if status in {ItemStatus.NOT_APPLICABLE, ItemStatus.NEEDS_VERIFICATION}:
                score = None
            elif status is ItemStatus.PASS:
                score = 4
            elif status is ItemStatus.PROBLEM and score is None and findings:
                score = min(finding.score for finding in findings)
            results.append(ItemResult(run_case_id=run_case_id, stage_attempt_id=stage_attempt_id, role=role, checklist_id=item_id, status=status, score=score, findings=findings, pending_concerns=pending_concerns, rationale=str(raw.get("rationale", ""))))
        return results
