"""API request/response models."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ------------------------------------------------------------------ auth / users
class LoginIn(BaseModel):
    email: str
    password: str


class UserOut(ORM):
    id: int
    email: str
    name: str
    role: str
    team: str
    title: str
    avatar_color: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut
    permissions: list[str]


# ------------------------------------------------------------------ cases
class CaseCreateIn(BaseModel):
    message: str = Field(min_length=3, max_length=8000)
    title: str | None = None


class MessageIn(BaseModel):
    content: str = Field(min_length=1, max_length=8000)


class ClassificationOverrideIn(BaseModel):
    label: str = Field(pattern="^(bug|feature|enhancement|config|duplicate)$")
    reason: str = Field(min_length=5, max_length=1000)


class MessageOut(ORM):
    id: int
    case_id: int
    author_type: str
    author_id: int | None
    author: UserOut | None = None
    content: str
    meta: dict[str, Any]
    created_at: datetime


class CaseSummaryOut(ORM):
    id: int
    key: str
    title: str
    stage: str
    type: str
    priority: str
    reopen_count: int = 0
    requester: UserOut
    agent_busy: bool
    cost_usd: float
    created_at: datetime
    updated_at: datetime


class ClassificationOut(ORM):
    id: int
    version: int
    label: str
    confidence: float
    rationale: str
    alt_label: str
    trigger: str
    decided_by: str
    superseded_by: int | None
    created_at: datetime


class FactOut(ORM):
    id: int
    key: str
    value: str
    confidence: float
    source_type: str
    source_ref: str
    status: str
    created_at: datetime


class StepOut(ORM):
    id: int
    run_id: int
    step_no: int
    kind: str
    model: str
    tool_name: str
    tool_args: dict[str, Any]
    result_status: str
    result_preview: str
    reasoning: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    latency_ms: int
    created_at: datetime


class CaseDetailOut(CaseSummaryOut):
    summary: str
    tokens_in: int
    tokens_out: int
    owner: UserOut | None = None
    messages: list[MessageOut] = []
    classifications: list[ClassificationOut] = []
    facts: list[FactOut] = []
    closed_at: datetime | None = None
    reopen_count: int = 0
    # What the agent remembers about the requester (shown to the requester and to staff)
    requester_memory: list[dict[str, Any]] = []


class EvidenceOut(ORM):
    id: int
    tool: str
    input: dict[str, Any]
    output: str
    summary: str
    created_at: datetime


class HypothesisOut(ORM):
    id: int
    statement: str
    rank: int
    status: str
    evidence_for: list[int]
    evidence_against: list[int]
    notes: str
    created_at: datetime
    updated_at: datetime


class FixAttemptOut(ORM):
    id: int
    hypothesis_id: int | None
    attempt_no: int
    branch: str
    edits: list[dict[str, Any]]
    diff: str
    test_command: str
    test_passed: bool | None
    test_output: str
    pr_url: str
    status: str
    created_at: datetime


class InvestigationOut(BaseModel):
    hypotheses: list[HypothesisOut]
    evidence: list[EvidenceOut]
    fix_attempts: list[FixAttemptOut]
    max_fix_attempts: int


class AuditOut(ORM):
    id: int
    case_id: int | None
    actor_type: str
    actor_id: str
    action: str
    payload: dict[str, Any]
    hash: str
    created_at: datetime


class NotificationOut(ORM):
    id: int
    case_id: int | None
    kind: str
    title: str
    body: str
    read: bool
    created_at: datetime


class KnowledgeOut(ORM):
    id: int
    kind: str
    title: str
    body: str
    tags: list[str]
    source: str
    authority: int
    version: int
    effective_from: datetime | None
    effective_to: datetime | None


class FaultIn(BaseModel):
    name: str
    enabled: bool
    params: dict[str, Any] | None = None


# ------------------------------------------------------------------ product (PRD, decisions, conflicts)
class UserRef(BaseModel):
    id: int
    name: str
    role: str
    team: str
    avatar_color: str


class DecisionOut(ORM):
    id: int
    topic: str
    statement: str
    status: str
    source_user: UserRef | None = None
    source_message_id: int | None
    approved_by: UserRef | None = None
    supersedes_id: int | None
    rationale: str
    created_at: datetime


class PrdOut(ORM):
    id: int
    version: int
    title: str
    body: dict[str, Any]
    status: str
    approved_by: UserRef | None = None
    approved_at: datetime | None
    created_at: datetime


class ConflictOut(ORM):
    id: int
    case_id: int
    topic: str
    summary: str
    suggestion: str
    status: str
    outcome: str
    resolution: str
    existing: DecisionOut
    incoming: DecisionOut
    winning: DecisionOut | None = None
    resolved_by: UserRef | None = None
    resolved_at: datetime | None
    created_at: datetime
    case_key: str = ""
    case_title: str = ""


class ApprovalOut(ORM):
    id: int
    case_id: int
    kind: str
    title: str
    details: dict[str, Any]
    requested_from_role: str
    status: str
    decided_by: UserRef | None = None
    reason: str
    created_at: datetime
    decided_at: datetime | None
    case_key: str = ""
    case_title: str = ""
    requester: UserRef | None = None
    can_decide: bool = False
    prd: PrdOut | None = None


class TicketOut(ORM):
    id: int
    key: str
    title: str
    description: str
    acceptance_criteria: list[str]
    status: str
    depends_on: list[str] = []
    # dependencies that are not done yet, e.g. [{"key": "ENG-101", "status": "in_progress"}]
    waiting_on: list[dict[str, str]] = []
    blocked_reason: str = ""
    external_ref: str = ""
    assignee: UserRef | None = None
    prd_version: int | None = None
    case_id: int | None = None
    case_key: str = ""
    case_title: str = ""
    case_stage: str = ""
    created_at: datetime
    updated_at: datetime | None = None


class TicketUpdateIn(BaseModel):
    status: str | None = None
    blocked_reason: str | None = Field(default=None, max_length=500)
    assignee_id: int | None = None
    external_ref: str | None = Field(default=None, max_length=200)


class ValidateIn(BaseModel):
    solved: bool
    comment: str = Field(default="", max_length=2000)


class ReopenIn(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


class FeedbackIn(BaseModel):
    target_type: str = Field(pattern=r"^(message|classification)$")
    target_id: int
    verdict: str = Field(pattern=r"^(up|down|correction)$")
    correction: str = Field(default="", max_length=2000)


class FeedbackOut(ORM):
    id: int
    target_type: str
    target_id: int
    verdict: str
    correction: str
    created_at: datetime


class FollowupOut(ORM):
    id: int
    case_id: int
    kind: str
    target_role: str
    target_user_id: int | None
    ref: str
    message: str
    due_at: datetime
    status: str
    attempts: int
    max_attempts: int
    last_attempt_at: datetime | None
    result: str
    created_by: str
    created_at: datetime
    case_key: str = ""
    case_title: str = ""
    target_name: str = ""


class FixMarkIn(BaseModel):
    action: str = Field(pattern=r"^(merged|closed)$")


class ProductOut(BaseModel):
    prds: list[PrdOut]
    decisions: list[DecisionOut]
    conflicts: list[ConflictOut]
    approvals: list[ApprovalOut]
    tickets: list[TicketOut]


class PrdDiffOut(BaseModel):
    from_version: int
    to_version: int
    sections: list[dict[str, Any]]


class ConflictResolveIn(BaseModel):
    outcome: str = Field(pattern="^(keep_existing|accept_new|combine)$")
    rationale: str = Field(min_length=5, max_length=1500)
    statement: str = Field(default="", max_length=600)


class ApprovalDecideIn(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    reason: str = Field(default="", max_length=1500)
