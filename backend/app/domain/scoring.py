from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from .models import (
    ChecklistItem,
    Finding,
    ItemResult,
    ItemStatus,
    PendingConcern,
    RoleResult,
    ScoreState,
    Usability,
)


AUTO_EVIDENCE_SIMILARITY_THRESHOLD = 0.15


def validate_item_results(
    results: Iterable[ItemResult], checklist: list[ChecklistItem], *, role: str
) -> list[str]:
    expected = {item.id for item in checklist if item.enabled}
    actual = [result.checklist_id for result in results]
    errors: list[str] = []
    if set(actual) != expected:
        missing = sorted(expected - set(actual))
        extra = sorted(set(actual) - expected)
        if missing:
            errors.append(f"缺少检查项: {', '.join(missing)}")
        if extra:
            errors.append(f"包含不属于当前 checklist 的检查项: {', '.join(extra)}")
    if len(actual) != len(set(actual)):
        errors.append("同一角色对同一检查项重复输出结果")
    for result in results:
        if result.status is ItemStatus.PASS and result.score != 4:
            errors.append(f"{result.checklist_id}: pass 必须为 4 分")
        if result.status is ItemStatus.PROBLEM and not result.findings:
            errors.append(f"{result.checklist_id}: problem 必须至少包含一个问题")
        if result.status is ItemStatus.PROBLEM and (result.score is None or result.score >= 4):
            errors.append(f"{result.checklist_id}: problem 必须带 0~3 分")
        if result.status in {ItemStatus.NOT_APPLICABLE, ItemStatus.NEEDS_VERIFICATION} and result.score is not None:
            errors.append(f"{result.checklist_id}: {result.status} 不允许带分数")
        for finding in result.findings:
            if finding.role != role:
                errors.append(f"{finding.id}: 问题角色与结果角色不一致")
            if finding.checklist_id != result.checklist_id:
                errors.append(f"{finding.id}: 问题检查项与结果检查项不一致")
    return errors


def enrich_findings_with_rationale(items: list[ItemResult], findings: list[Finding]) -> list[Finding]:
    rationale_by_checklist = {
        item.checklist_id: item.rationale
        for item in items
        if item.rationale
    }
    return [
        finding.model_copy(
            update={
                "summary": finding.summary or rationale_by_checklist.get(finding.checklist_id, ""),
                "explanation": finding.explanation or rationale_by_checklist.get(finding.checklist_id, ""),
            }
        )
        for finding in findings
    ]


def attach_evidence_to_findings(findings: list[Finding], evidence: list[Any]) -> list[Finding]:
    """将模型漏填的证据 ID 按问题文本与证据内容自动关联。"""
    usable = [
        item for item in evidence
        if getattr(item, "id", None)
        and (getattr(item, "url", None) or getattr(item, "source_type", "") == "document")
        and getattr(item, "retrieval_status", "success") == "success"
    ]
    if not usable:
        return findings
    linked: list[Finding] = []
    for finding in findings:
        existing_ids = [value for value in finding.evidence_ids if any(item.id == value for item in usable)]
        if existing_ids:
            linked.append(finding.model_copy(update={"evidence_ids": list(dict.fromkeys(existing_ids))}))
            continue
        finding_text = _finding_text(finding)
        scored = []
        for item in usable:
            evidence_text = _normalise(" ".join(
                part for part in (item.title, item.excerpt, item.query_text)
                if part
            ))
            finding_grams = _bigrams(finding_text)
            evidence_grams = _bigrams(evidence_text)
            similarity = (
                len(finding_grams & evidence_grams) / len(finding_grams | evidence_grams)
                if finding_grams and evidence_grams else 0
            )
            scored.append((similarity, item))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        if scored and scored[0][0] >= AUTO_EVIDENCE_SIMILARITY_THRESHOLD:
            linked.append(finding.model_copy(update={"evidence_ids": [scored[0][1].id]}))
        else:
            linked.append(finding)
    return linked


def aggregate_role_result(
    *,
    role: str,
    stage_attempt_id: str,
    items: list[ItemResult],
    checklist: list[ChecklistItem],
    errors: list[str] | None = None,
) -> RoleResult:
    stage_errors = list(errors or [])
    stage_errors.extend(validate_item_results(items, checklist, role=role))
    if stage_errors:
        return RoleResult(
            role=role,
            stage_attempt_id=stage_attempt_id,
            score=None,
            score_state=ScoreState.FAILED,
            usability=None,
            items=items,
            findings=enrich_findings_with_rationale(
                items,
                [finding for item in items for finding in item.findings],
            ),
            pending_concerns=[concern for item in items for concern in item.pending_concerns],
            coverage=_coverage(items, checklist),
            errors=stage_errors,
        )

    applicable = [item for item in items if item.status is not ItemStatus.NOT_APPLICABLE]
    known_scores = [item.score for item in applicable if item.score is not None]
    pending = any(
        item.status is ItemStatus.NEEDS_VERIFICATION or item.pending_concerns
        for item in items
    )
    findings = enrich_findings_with_rationale(
        items,
        [finding for item in items for finding in item.findings],
    )
    pending_concerns = [concern for item in items for concern in item.pending_concerns]
    score = min(known_scores) if known_scores else None
    if not applicable:
        state = ScoreState.NO_APPLICABLE
        usability = None
    elif pending and score is None:
        state = ScoreState.PENDING
        usability = None
    elif pending:
        state = ScoreState.PROVISIONAL
        usability = Usability.BADCASE if score is not None and score <= 1 else Usability.USABLE
    else:
        state = ScoreState.COMPLETE
        usability = Usability.BADCASE if score is not None and score <= 1 else Usability.USABLE
    return RoleResult(
        role=role,
        stage_attempt_id=stage_attempt_id,
        score=score,
        score_state=state,
        usability=usability,
        items=items,
        findings=findings,
        pending_concerns=pending_concerns,
        coverage=_coverage(items, checklist),
    )


def _coverage(items: list[ItemResult], checklist: list[ChecklistItem]):
    by_id = {item.checklist_id: item for item in items}
    return [
        {
            "checklist_id": item.id,
            "check_state": by_id[item.id].status.value if item.id in by_id else "missing",
            "note": by_id[item.id].rationale if item.id in by_id else "未返回",
        }
        for item in checklist
        if item.enabled
    ]


def _normalise(value: str | None) -> str:
    return re.sub(r"\s+", " ", (value or "").strip().lower())


def _finding_text(finding: Finding) -> str:
    return _normalise(" ".join(
        part for part in (finding.summary, finding.explanation, finding.answer_quote)
        if part
    ))


def _bigrams(value: str) -> set[str]:
    compact = value.replace(" ", "")
    return {compact[index:index + 2] for index in range(len(compact) - 1)}


def _same_finding(left: Finding, right: Finding) -> bool:
    if _normalise(left.checklist_id) != _normalise(right.checklist_id):
        return False
    if _normalise(left.label) != _normalise(right.label):
        return False
    left_text = _finding_text(left)
    right_text = _finding_text(right)
    left_quote = _normalise(left.answer_quote)
    right_quote = _normalise(right.answer_quote)
    if (
        (left_quote and left_quote in right_text)
        or (right_quote and right_quote in left_text)
    ):
        return True
    left_location = _normalise(left.location)
    right_location = _normalise(right.location)
    if left_location and right_location and left_location == right_location:
        return True
    if left_location and right_location and left_location != right_location:
        return False
    if not left_text or not right_text:
        return False
    if left_text in right_text or right_text in left_text:
        return True
    left_grams = _bigrams(left_text)
    right_grams = _bigrams(right_text)
    if not left_grams or not right_grams:
        return False
    similarity = len(left_grams & right_grams) / len(left_grams | right_grams)
    return similarity >= 0.18


def deduplicate_findings(existing: list[Finding], candidates: list[Finding]) -> tuple[list[Finding], list[Finding]]:
    """返回 (新增问题, 被过滤/标记为重复的问题)。"""
    fingerprints: dict[tuple[str, str, str], Finding] = {}
    for finding in existing:
        key = (_normalise(finding.checklist_id), _normalise(finding.location), _normalise(finding.summary))
        fingerprints[key] = finding
    added: list[Finding] = []
    duplicates: list[Finding] = []
    for finding in candidates:
        key = (_normalise(finding.checklist_id), _normalise(finding.location), _normalise(finding.summary))
        duplicate_of = fingerprints.get(key)
        if duplicate_of is None:
            duplicate_of = next(
                (original for original in [*existing, *added] if _same_finding(original, finding)),
                None,
            )
        if duplicate_of is not None:
            duplicates.append(finding.model_copy(update={"possible_duplicate_of": duplicate_of.id}))
            continue
        fingerprints[key] = finding
        added.append(finding)
    return added, duplicates


def aggregate_finder(
    *,
    executor: RoleResult,
    finder: RoleResult | None,
    stage_attempt_id: str,
) -> tuple[int | None, ScoreState, int | None, list[Finding], list[PendingConcern]]:
    if finder is None or finder.score_state is ScoreState.FAILED:
        return None, ScoreState.FAILED, None, [], []
    added, _ = deduplicate_findings(executor.findings, finder.findings)
    new_min = min((finding.score for finding in added), default=None)
    pending = bool(executor.pending_concerns or finder.pending_concerns)
    scores = [score for score in (executor.score, new_min) if score is not None]
    suggested = min(scores) if scores else None
    if executor.score_state is ScoreState.FAILED:
        state = ScoreState.FAILED
    elif executor.score_state is ScoreState.NO_APPLICABLE and finder.score_state is ScoreState.NO_APPLICABLE and not pending:
        state = ScoreState.NO_APPLICABLE
    elif executor.score is None and not scores:
        state = ScoreState.PENDING
    elif pending or finder.score_state in {ScoreState.PENDING, ScoreState.PROVISIONAL}:
        state = ScoreState.PROVISIONAL if suggested is not None else ScoreState.PENDING
    else:
        state = ScoreState.NO_APPLICABLE if suggested is None else ScoreState.COMPLETE
    return new_min, state, suggested, added, finder.pending_concerns
