"""Product tools: decisions, conflicts, PRD versions, approval requests and tickets.

The tools are thin: the rules (agreed decisions are binding, only people agree,
approval and ticket preconditions) live in ``agent/product.py`` and are shared with
the human endpoints. A rule violation comes back to the model as a ToolError with
the reason, so it can change approach.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .. import product
from .registry import ToolContext, ToolError, tool

TOPIC = r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)*$"


def _guard(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc


class ProposeDecisionArgs(BaseModel):
    topic: str = Field(pattern=TOPIC, max_length=80,
                       description="Stable dotted key for what is being decided, e.g. scope.phase1, export.format, "
                                   "success.metric. One decision per topic.")
    statement: str = Field(min_length=5, max_length=600, description="The decision in one or two plain sentences.")
    status: Literal["proposed", "agreed"] = Field(
        default="proposed",
        description="'agreed' only when a person with standing (the requester, a PM or an approver) said so: cite "
                    "their message in source_message_id. Your own suggestions are always 'proposed'.")
    source_message_id: int | None = Field(
        default=None, description="Id of the message where a person stated or agreed this (message #N in the "
                                  "transcript). Leave empty for your own suggestion.")
    rationale: str = Field(default="", max_length=600, description="Why, in the stakeholder's terms.")


@tool("propose_decision", """
Record a product decision on a topic: 'proposed' (a suggestion or an unconfirmed ask) or 'agreed' (a person with
standing agreed it in a message you cite). Agreed decisions become PRD requirements. A statement that contradicts
an agreed decision is refused: use raise_conflict for that.
""", "product", ProposeDecisionArgs)
def propose_decision(ctx: ToolContext, a: ProposeDecisionArgs) -> dict:
    row, prev = _guard(product.add_decision, ctx.db, ctx.case, topic=a.topic, statement=a.statement,
                       status=a.status, rationale=a.rationale, source_message_id=a.source_message_id,
                       emit=ctx.emit)
    out = {"decision_id": row.id, "topic": row.topic, "status": row.status}
    if prev:
        out["replaced_proposal"] = prev.id
    return out


class RaiseConflictArgs(BaseModel):
    topic: str = Field(pattern=TOPIC, max_length=80, description="Topic of the agreed decision being contradicted.")
    new_statement: str = Field(min_length=5, max_length=600, description="What the new input asks for, faithfully.")
    source_message_id: int = Field(description="The message where the person said it.")
    summary: str = Field(min_length=20, max_length=1500,
                         description="Message posted in the case: what is agreed, by whom and why; what the new "
                                     "input asks and why; that the agreed decision stays in force until a PM or "
                                     "approver decides. Markdown allowed.")
    suggestion: str = Field(default="", max_length=800,
                            description="Your proposed way out (often an alternative that meets both needs).")


@tool("raise_conflict", """
Surface new input that contradicts an agreed decision. Creates a conflict for a PM or approver to resolve, records
the new input as a proposal, notifies the deciders and keeps the agreed decision active. Never overwrite an agreed
decision any other way.
""", "product", RaiseConflictArgs)
def raise_conflict(ctx: ToolContext, a: RaiseConflictArgs) -> dict:
    conflict, new = _guard(product.raise_conflict, ctx.db, ctx.case, topic=a.topic, new_statement=a.new_statement,
                           source_message_id=a.source_message_id, summary=a.summary, suggestion=a.suggestion,
                           emit=ctx.emit)
    return {"conflict_id": conflict.id, "incoming_decision_id": new.id, "agreed_decision_id": conflict.decision_a_id,
            "status": "open: the agreed decision stays in force until a PM or approver resolves it"}


class Alternative(BaseModel):
    option: str = Field(min_length=3, max_length=300)
    tradeoffs: str = Field(default="", max_length=500, description="Cost, risk, time to value, what it does not solve.")
    recommended: bool = False


class UpdatePrdArgs(BaseModel):
    change_summary: str = Field(min_length=5, max_length=500, description="What changed in this version and why.")
    title: str = Field(default="", max_length=200)
    problem: str = Field(default="", max_length=2000, description="The underlying business problem, not a solution.")
    affected_users: str = Field(default="", max_length=1000, description="Who is affected and how many.")
    current_workaround: str = Field(default="", max_length=1000)
    impact: str = Field(default="", max_length=1000, description="Impact in numbers (time, money, volume).")
    success_metrics: list[str] = Field(default_factory=list, max_length=6,
                                       description="Measurable: metric, baseline, target, how measured.")
    alternatives: list[Alternative] = Field(default_factory=list, max_length=5,
                                            description="At least one alternative to what was asked.")
    existing_capabilities: list[str] = Field(default_factory=list, max_length=8)
    acceptance_criteria: list[str] = Field(default_factory=list, max_length=12,
                                           description="Testable statements (Given / When / Then is fine).")
    edge_cases: list[str] = Field(default_factory=list, max_length=10)
    dependencies: list[str] = Field(default_factory=list, max_length=8)
    open_questions: list[str] = Field(default_factory=list, max_length=10)
    out_of_scope: list[str] = Field(default_factory=list, max_length=8)


@tool("update_prd", """
Write a new PRD version. Requirements, proposed items and open conflicts are rebuilt from the decision table (you
cannot write requirements directly: agree them with propose_decision first). Sections you omit are carried over from
the previous version; pass an empty list to clear one (e.g. open_questions once answered). Earlier versions are kept for comparison.
""", "product", UpdatePrdArgs)
def update_prd(ctx: ToolContext, a: UpdatePrdArgs) -> dict:
    # Only what the model actually passed: omitted sections carry over, an explicit [] clears a list.
    sections = a.model_dump(include=a.model_fields_set - {"change_summary", "title"})
    if "alternatives" in sections:
        sections["alternatives"] = [x.model_dump() for x in a.alternatives]
    row = _guard(product.build_prd_version, ctx.db, ctx.case, title=a.title, sections=sections,
                 change_summary=a.change_summary, emit=ctx.emit)
    body = row.body
    blockers = product.approval_blockers(ctx.db, ctx.case, row)
    return {"prd_id": row.id, "version": row.version, "requirements": len(body["requirements"]),
            "proposed": len(body["proposed"]), "open_conflicts": len(body["conflicts"]),
            "ready_for_approval": not blockers, "blockers": blockers}


class RequestApprovalArgs(BaseModel):
    summary: str = Field(min_length=20, max_length=1500,
                         description="Message to the approver and the requester: what is being approved, the key "
                                     "decisions, what changed since the last approved version, open risks.")
    approver_role: Literal["approver", "pm", "compliance"] = "approver"


@tool("request_approval", """
Send the latest PRD version for stakeholder approval and end your turn. Refused while conflicts are open, without
agreed requirements, a success metric or acceptance criteria. The case waits until the approver decides.
""", "product", RequestApprovalArgs)
def request_approval(ctx: ToolContext, a: RequestApprovalArgs) -> dict:
    appr = _guard(product.request_prd_approval, ctx.db, ctx.case, summary=a.summary, role=a.approver_role,
                  emit=ctx.emit)
    ctx.end_turn = "approval"
    return {"approval_id": appr.id, "status": "pending", "requested_from": a.approver_role}


class CreateTicketArgs(BaseModel):
    title: str = Field(min_length=5, max_length=200, description="Engineering task in plain words.")
    description: str = Field(min_length=20, max_length=3000,
                             description="What to build and why, referencing the PRD requirements (topics).")
    acceptance_criteria: list[str] = Field(min_length=1, max_length=10, description="Testable, from the PRD.")
    depends_on: list[str] = Field(default_factory=list, description="Keys of tickets this one waits for (ENG-101).")


@tool("create_ticket", """
Create an engineering ticket from the approved PRD, with acceptance criteria and dependencies. Only after the PRD
is approved and no conflict is open. Moves the case to tracking.
""", "product", CreateTicketArgs)
def create_ticket(ctx: ToolContext, a: CreateTicketArgs) -> dict:
    t = _guard(product.create_ticket, ctx.db, ctx.case, title=a.title, description=a.description,
               acceptance_criteria=a.acceptance_criteria, depends_on=a.depends_on, emit=ctx.emit)
    return {"ticket": t.key, "status": t.status, "stage": ctx.case.stage}
