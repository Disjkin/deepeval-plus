from __future__ import annotations

from datetime import date, datetime, timezone
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:12]}"


class Category(StrEnum):
    KNOWLEDGE_QA = "knowledge_qa"
    CULTURAL_CREATION = "cultural_creation"
    DOCUMENT_UNDERSTANDING = "document_understanding"


class EvaluationMode(StrEnum):
    SINGLE_TURN = "single_turn"
    MULTI_TURN = "multi_turn"


class FactCheckPolicy(StrEnum):
    AS_NEEDED = "as_needed"
    REQUIRED = "required"
    NOT_REQUIRED = "not_required"


class ItemStatus(StrEnum):
    PASS = "pass"
    PROBLEM = "problem"
    NOT_APPLICABLE = "not_applicable"
    NEEDS_VERIFICATION = "needs_verification"


class ScoreState(StrEnum):
    COMPLETE = "complete"
    PROVISIONAL = "provisional"
    PENDING = "pending"
    NO_APPLICABLE = "no_applicable"
    FAILED = "failed"
    NOT_RUN = "not_run"


class Usability(StrEnum):
    USABLE = "usable"
    BADCASE = "badcase"


class RunStatus(StrEnum):
    DRAFT = "draft"
    VALIDATED = "validated"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    COMPLETED_WITH_WARNINGS = "completed_with_warnings"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


class ExecutionStatus(StrEnum):
    SUCCESS = "成功"
    WITH_PENDING = "有待核验"
    PARTIAL_FAILURE = "部分失败"
    FAILURE = "失败"
    CANCELLED = "已取消"
    WAITING_RATE_LIMIT = "等待限流"
    WAITING_HUMAN = "等待人工处理"


class ChecklistItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    dimension: str
    label: str
    criterion: str
    applicable_when: str | None = None
    score_rules: dict[int, str] = Field(default_factory=dict)
    fact_check_policy: FactCheckPolicy = FactCheckPolicy.AS_NEEDED
    enabled: bool = True

    @field_validator("score_rules")
    @classmethod
    def validate_score_rules(cls, value: dict[int, str]) -> dict[int, str]:
        invalid = set(value) - set(range(5))
        if invalid:
            raise ValueError(f"score_rules 包含非法分值: {sorted(invalid)}")
        return value


class ChecklistVersion(BaseModel):
    id: str = Field(default_factory=lambda: new_id("checklist"))
    category: Category
    source_filename: str
    source_markdown: str
    normalized_items: list[ChecklistItem]
    parser_version: str = "1"
    content_hash: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class CaseAttachment(BaseModel):
    id: str = Field(default_factory=lambda: new_id("attachment"))
    filename: str
    extension: str = ""
    content_hash: str
    size_bytes: int = 0
    storage_path: str
    source_sheet: str
    source_row: int
    source_column: int | None = None
    anchor_cell: str | None = None
    extraction_status: str = "success"
    error: str | None = None


class CaseSnapshot(BaseModel):
    id: str = Field(default_factory=lambda: new_id("case"))
    dataset_id: str
    source_sheet: str
    source_row: int
    original_case_id: str
    category: Category
    query: str
    answer: str = ""
    history: str | None = None
    reference_material: str | None = None
    evaluation_as_of: date
    attachments: list[CaseAttachment] = Field(default_factory=list)
    original_columns: dict[str, Any] = Field(default_factory=dict)
    content_hash: str


class Claim(BaseModel):
    id: str = Field(default_factory=lambda: new_id("claim"))
    created_by: str
    statement: str
    answer_quote: str | None = None
    location: str | None = None
    checklist_ids: list[str] = Field(default_factory=list)
    verification_reason: str = ""
    target_time: str | None = None
    verification_method: str = "none"
    suggested_queries: list[str] = Field(default_factory=list)


class Evidence(BaseModel):
    id: str = Field(default_factory=lambda: new_id("evidence"))
    run_id: str
    source_type: str
    url: str | None = None
    title: str = ""
    excerpt: str = ""
    content_hash: str = ""
    published_at: datetime | None = None
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    query_text: str | None = None
    target_time: str | None = None
    retrieval_status: str = "success"
    provenance: dict[str, Any] = Field(default_factory=dict)


class ClaimAssessment(BaseModel):
    claim_id: str
    role: str
    stage_attempt_id: str
    verdict: str
    evidence_ids: list[str] = Field(default_factory=list)
    explanation: str = ""


class Finding(BaseModel):
    id: str = Field(default_factory=lambda: new_id("finding"))
    role: str
    checklist_id: str
    label: str
    score: int = Field(ge=0, le=3)
    summary: str
    answer_quote: str | None = None
    location: str | None = None
    query_requirement: str | None = None
    explanation: str
    score_rule_basis: str = ""
    evidence_ids: list[str] = Field(default_factory=list)
    claim_ids: list[str] = Field(default_factory=list)
    novelty_reason: str | None = None
    possible_duplicate_of: str | None = None


class PendingConcern(BaseModel):
    id: str = Field(default_factory=lambda: new_id("pending"))
    checklist_id: str
    claim_ids: list[str] = Field(default_factory=list)
    description: str
    reason: str


class ItemResult(BaseModel):
    run_case_id: str
    stage_attempt_id: str
    role: str
    checklist_id: str
    status: ItemStatus
    score: int | None = Field(default=None, ge=0, le=4)
    findings: list[Finding] = Field(default_factory=list)
    pending_concerns: list[PendingConcern] = Field(default_factory=list)
    rationale: str = ""

    @field_validator("score")
    @classmethod
    def score_is_integer(cls, value: int | None) -> int | None:
        if value is not None and value not in range(5):
            raise ValueError("分数必须是 0、1、2、3、4")
        return value


class Coverage(BaseModel):
    checklist_id: str
    check_state: str
    note: str = ""


class RoleResult(BaseModel):
    role: str
    stage_attempt_id: str
    score: int | None = Field(default=None, ge=0, le=4)
    score_state: ScoreState
    usability: Usability | None = None
    items: list[ItemResult] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    pending_concerns: list[PendingConcern] = Field(default_factory=list)
    coverage: list[Coverage] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class CaseResult(BaseModel):
    run_id: str
    case_snapshot_id: str
    checklist_version_id: str
    executor: RoleResult | None = None
    finder: RoleResult | None = None
    finder_new_issue_min_score: int | None = Field(default=None, ge=0, le=3)
    finder_suggested_score: int | None = Field(default=None, ge=0, le=4)
    finder_score_state: ScoreState = ScoreState.NOT_RUN
    human_final_score: int | None = Field(default=None, ge=0, le=4)
    human_note: str | None = None
    execution_status: ExecutionStatus = ExecutionStatus.SUCCESS
    evidence: list[Evidence] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class RunConfig(BaseModel):
    provider: str = "demo"
    executor_profile: str | None = None
    finder_profile: str | None = None
    precheck_profile: str | None = None
    search_enabled: bool = False
    search_provider: str = "doubao_web_search"
    doubao_search_base_url: str = ""
    doubao_search_timeout_seconds: float = Field(default=30, gt=0)
    doubao_search_max_results: int = Field(default=5, ge=1, le=20)
    browser_agent_base_url: str = ""
    browser_agent_profile_id: str | None = None
    browser_agent_timeout_seconds: float = Field(default=30, gt=0)
    browser_agent_poll_interval_seconds: float = Field(default=1, gt=0)
    max_search_requests: int = Field(default=100, ge=0)
    max_content_requests: int = Field(default=300, ge=0)
    max_concurrency: int = Field(default=3, ge=1)


class Run(BaseModel):
    id: str = Field(default_factory=lambda: new_id("run"))
    dataset_id: str
    checklist_version_ids: dict[Category, str]
    config: RunConfig = Field(default_factory=RunConfig)
    status: RunStatus = RunStatus.DRAFT
    case_results: list[CaseResult] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    started_at: datetime | None = None
    finished_at: datetime | None = None
    errors: list[str] = Field(default_factory=list)


class Dataset(BaseModel):
    id: str = Field(default_factory=lambda: new_id("dataset"))
    filename: str
    source_sheet: str
    evaluation_mode: EvaluationMode = EvaluationMode.SINGLE_TURN
    cases: list[CaseSnapshot]
    headers: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
