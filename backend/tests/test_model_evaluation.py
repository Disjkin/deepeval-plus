from app.domain.models import ChecklistItem, ItemStatus
from app.providers.model_evaluation import ChatCompletionsEvaluationProvider


def test_problem_without_findings_gets_structured_fallback():
    checklist = [
        ChecklistItem(
            id="D06",
            dimension="时效性",
            label="时效性",
            criterion="",
            score_rules={i: str(i) for i in range(5)},
        )
    ]
    results = ChatCompletionsEvaluationProvider._results_from_payload(
        payload={
            "items": [{
                "checklist_id": "D06",
                "status": "problem",
                "score": 1,
                "rationale": "答案中的当日涨跌幅与证据冲突。",
                "findings": [],
                "pending_concerns": [],
            }]
        },
        role="finder",
        run_case_id="case",
        stage_attempt_id="attempt",
        checklist=checklist,
    )
    assert results[0].status is ItemStatus.PROBLEM
    assert results[0].score == 1
    assert len(results[0].findings) == 1
    assert results[0].findings[0].explanation == "答案中的当日涨跌幅与证据冲突。"


def test_string_id_fields_are_not_split_into_characters():
    checklist = [
        ChecklistItem(
            id="D06",
            dimension="时效性",
            label="时效性",
            criterion="",
            score_rules={i: str(i) for i in range(5)},
        )
    ]
    results = ChatCompletionsEvaluationProvider._results_from_payload(
        payload={
            "items": [{
                "checklist_id": "D06",
                "status": "problem",
                "score": 1,
                "rationale": "证据冲突。",
                "findings": [{
                    "summary": "证据冲突",
                    "explanation": "证据冲突",
                    "score": 1,
                    "evidence_ids": "evidence_1",
                    "claim_ids": "claim_1",
                }],
                "pending_concerns": [],
            }]
        },
        role="finder",
        run_case_id="case",
        stage_attempt_id="attempt",
        checklist=checklist,
    )
    assert results[0].findings[0].evidence_ids == ["evidence_1"]
    assert results[0].findings[0].claim_ids == ["claim_1"]
