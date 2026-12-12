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
