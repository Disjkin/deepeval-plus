import json

from app.domain.models import ChecklistItem, ItemStatus
from app.providers.model_base import ModelResponse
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


def test_multi_turn_history_is_sent_with_current_answer_instruction():
    class FakeProvider:
        max_output_tokens = 1000
        timeout_seconds = 30

        def __init__(self):
            self.request = None

        async def generate_structured(self, request):
            self.request = request
            return ModelResponse(
                raw_text="{}",
                parsed_payload={
                    "items": [{
                        "checklist_id": "D01",
                        "status": "pass",
                        "score": 4,
                        "rationale": "通过",
                    }]
                },
            )

        async def repair_structured(self, request, response, error):
            raise AssertionError(error)

    checklist = [
        ChecklistItem(
            id="D01",
            dimension="相关性",
            label="相关性",
            criterion="",
            score_rules={i: str(i) for i in range(5)},
        )
    ]
    fake = FakeProvider()
    provider = ChatCompletionsEvaluationProvider(executor=fake, finder=fake, executor_model="m", finder_model="m")

    import asyncio

    asyncio.run(provider.evaluate_executor(
        run_case_id="case",
        answer="第四轮回答",
        checklist=checklist,
        stage_attempt_id="attempt",
        query="第四轮问题",
        history="用户：前三轮\n助手：前三轮回答",
    ))

    prompt = json.loads(fake.request.messages[1]["content"])
    assert prompt["history"] == "用户：前三轮\n助手：前三轮回答"
    assert prompt["answer"] == "第四轮回答"
    assert "只评价当前 answer" in prompt["instruction"]
