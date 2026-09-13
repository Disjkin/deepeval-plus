from app.domain.models import ChecklistItem, Evidence, Finding, ItemResult, ItemStatus, ScoreState
from app.domain.scoring import aggregate_finder, aggregate_role_result, attach_evidence_to_findings, deduplicate_findings


def checklist():
    return [
        ChecklistItem(id="A", dimension="1", label="相关性", criterion="", score_rules={i: str(i) for i in range(5)}),
        ChecklistItem(id="B", dimension="2", label="遵从性", criterion="", score_rules={i: str(i) for i in range(5)}),
        ChecklistItem(id="C", dimension="3", label="逻辑性", criterion="", score_rules={i: str(i) for i in range(5)}),
    ]


def item(case_id, attempt, role, item_id, status, score, finding=None, pending=None, rationale=""):
    return ItemResult(run_case_id=case_id, stage_attempt_id=attempt, role=role, checklist_id=item_id, status=status, score=score, findings=[finding] if finding else [], pending_concerns=pending or [], rationale=rationale)


def finding(role, item_id, score, summary, location="answer[0:1]"):
    return Finding(role=role, checklist_id=item_id, label=item_id, score=score, summary=summary, location=location, explanation=summary)


def test_executor_uses_lowest_score_and_badcase_boundary():
    results = [
        item("case", "attempt", "executor", "A", ItemStatus.PASS, 4),
        item("case", "attempt", "executor", "B", ItemStatus.PROBLEM, 3, finding("executor", "B", 3, "minor")),
        item("case", "attempt", "executor", "C", ItemStatus.PROBLEM, 1, finding("executor", "C", 1, "bad")),
    ]
    result = aggregate_role_result(role="executor", stage_attempt_id="attempt", items=results, checklist=checklist())
    assert result.score == 1
    assert result.usability.value == "badcase"
    assert result.score_state is ScoreState.COMPLETE


def test_invalid_or_incomplete_results_fail_instead_of_ignoring_missing_items():
    result = aggregate_role_result(
        role="executor",
        stage_attempt_id="attempt",
        items=[item("case", "attempt", "executor", "A", ItemStatus.PASS, 4)],
        checklist=checklist(),
    )
    assert result.score is None
    assert result.score_state is ScoreState.FAILED
    assert result.errors


def test_problem_items_must_have_non_passing_score():
    result = aggregate_role_result(
        role="executor",
        stage_attempt_id="attempt",
        items=[
            item("case", "attempt", "executor", "A", ItemStatus.PROBLEM, 4, finding("executor", "A", 1, "bad")),
            item("case", "attempt", "executor", "B", ItemStatus.PASS, 4),
            item("case", "attempt", "executor", "C", ItemStatus.PASS, 4),
        ],
        checklist=checklist(),
    )
    assert result.score_state is ScoreState.FAILED
    assert any("problem 必须带 0~3 分" in error for error in result.errors)


def test_pending_never_gets_a_fabricated_score():
    from app.domain.models import PendingConcern

    results = [
        item("case", "attempt", "executor", "A", ItemStatus.PASS, 4),
        item("case", "attempt", "executor", "B", ItemStatus.NEEDS_VERIFICATION, None, pending=[PendingConcern(checklist_id="B", description="need evidence", reason="no search")]),
        item("case", "attempt", "executor", "C", ItemStatus.PASS, 4),
    ]
    result = aggregate_role_result(role="executor", stage_attempt_id="attempt", items=results, checklist=checklist())
    assert result.score == 4
    assert result.score_state is ScoreState.PROVISIONAL
    assert result.usability.value == "usable"


def test_finder_new_issue_lowers_suggestion_without_overwriting_executor():
    executor = aggregate_role_result(
        role="executor", stage_attempt_id="e", items=[
            item("case", "e", "executor", "A", ItemStatus.PASS, 4),
            item("case", "e", "executor", "B", ItemStatus.PASS, 4),
            item("case", "e", "executor", "C", ItemStatus.PASS, 4),
        ], checklist=checklist(),
    )
    new = finding("finder", "B", 1, "finder found a distinct issue", "answer[8:9]")
    finder = aggregate_role_result(
        role="finder", stage_attempt_id="f", items=[
            item("case", "f", "finder", "A", ItemStatus.PASS, 4),
            item("case", "f", "finder", "B", ItemStatus.PROBLEM, 1, new),
            item("case", "f", "finder", "C", ItemStatus.PASS, 4),
        ], checklist=checklist(),
    )
    new_min, state, suggested, added, _ = aggregate_finder(executor=executor, finder=finder, stage_attempt_id="f")
    assert executor.score == 4
    assert new_min == 1
    assert suggested == 1
    assert len(added) == 1
    assert state is ScoreState.COMPLETE


def test_exact_duplicate_is_removed_but_same_label_different_location_is_kept():
    original = finding("executor", "B", 1, "same issue", "answer[0:1]")
    exact = finding("finder", "B", 1, "same issue", "answer[0:1]")
    distinct = finding("finder", "B", 1, "same issue", "answer[8:9]")
    added, duplicate = deduplicate_findings([original], [exact, distinct])
    assert len(duplicate) == 1
    assert len(added) == 1
    assert added[0].location == "answer[8:9]"


def test_finding_reason_falls_back_to_item_rationale():
    problem = Finding(
        role="executor",
        checklist_id="B",
        label="遵从性",
        score=3,
        summary="",
        explanation="",
    )
    result = aggregate_role_result(
        role="executor",
        stage_attempt_id="attempt",
        items=[
            item("case", "attempt", "executor", "A", ItemStatus.PASS, 4),
            item("case", "attempt", "executor", "B", ItemStatus.PROBLEM, 3, problem, rationale="模型判定为中断，核心信息已交付。"),
            item("case", "attempt", "executor", "C", ItemStatus.PASS, 4),
        ],
        checklist=checklist(),
    )
    assert result.findings[0].explanation == "模型判定为中断，核心信息已交付。"


def test_semantically_same_finding_is_not_reported_as_new():
    original = Finding(
        role="executor",
        checklist_id="D13",
        label="权威性",
        score=2,
        summary="",
        explanation="答案声称来自网络搜索及中国人民银行授权公布的中间价，但未给出可核查的来源链接或出处细节，来源可识别性和可核查性不足。",
    )
    review = Finding(
        role="finder",
        checklist_id="D13",
        label="权威性",
        score=2,
        summary="答案引用中间价数据但无任何可核查来源链接，重要依据难以核查",
        explanation="声称来自央行授权公布的中间价却未提供出处，无法定位和验证数值真实性",
    )
    added, duplicates = deduplicate_findings([original], [review])
    assert added == []
    assert duplicates[0].possible_duplicate_of == original.id


def test_missing_evidence_id_is_attached_to_fact_finding():
    finding = Finding(
        role="executor",
        checklist_id="D06",
        label="时效性",
        score=1,
        summary="特斯拉当日涨跌幅与证据冲突",
        explanation="证据显示特斯拉涨超2%，回答却称下跌0.71%。",
    )
    source = Evidence(
        id="evidence-stock",
        run_id="run",
        source_type="web",
        title="美股开盘：特斯拉涨超2%",
        url="https://example.com/stock",
        excerpt="8月7日特斯拉涨超2%。",
        query_text="2026年8月7日特斯拉股价涨跌幅",
    )
    linked = attach_evidence_to_findings([finding], [source])
    assert linked[0].evidence_ids == ["evidence-stock"]
