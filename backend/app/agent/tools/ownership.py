"""Ownership tools: follow-ups, ticket status, closing / reopening and requester memory.

Rules live in ``agent/lifecycle.py``, ``agent/followups.py`` and ``agent/learning.py`` (shared with the
human endpoints); a rule violation reaches the model as a ToolError with the reason.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select

from ...models import Followup, Message, Ticket
from .. import followups, learning, lifecycle
from .registry import ToolContext, ToolError, tool


def _guard(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except (ValueError, PermissionError) as exc:
        raise ToolError(str(exc)) from exc


class ScheduleFollowupArgs(BaseModel):
    message: str = Field(min_length=10, max_length=600,
                         description="What will be posted and sent when it fires: specific, polite, one ask.")
    target: Literal["requester", "pm", "engineer", "approver", "compliance"] = Field(
        description="Who it is for. 'requester' is this case's requester.")
    due_in_hours: float = Field(ge=0.25, le=24 * 14, description="When to send it, in hours from now.")


@tool("schedule_followup", """
Schedule a one-off in-app follow-up (a reminder you owe someone), e.g. "check with Finance on Monday whether the
reconciliation matches". Standard chases (pending approvals, unanswered questions, open tickets, validation) are
scheduled automatically: do not duplicate them.
""", "ownership", ScheduleFollowupArgs)
def schedule_followup(ctx: ToolContext, a: ScheduleFollowupArgs) -> dict:
    n = len(list(ctx.db.execute(select(Followup.id).where(
        Followup.case_id == ctx.case.id, Followup.kind == "custom",
        Followup.status == "pending"))))
    if n >= 3:
        raise ToolError("This case already has 3 pending custom follow-ups. Let them fire first.")
    f = followups.schedule(
        ctx.db, ctx.case, kind="custom", ref=f"custom:{n + 1}:{a.message[:20]}", message=a.message,
        target_user_id=ctx.case.requester_id if a.target == "requester" else None,
        target_role="" if a.target == "requester" else a.target, due_in_minutes=a.due_in_hours * 60,
        created_by="agent")
    if f is None:
        raise ToolError("An identical follow-up is already scheduled.")
    ctx.emit("followups.updated", {"followup_id": f.id})
    return {"followup_id": f.id, "due_at": f.due_at.isoformat(timespec="minutes")}


class UpdateTicketArgs(BaseModel):
    ticket: str = Field(pattern=r"^ENG-\d+$", description="Ticket key, e.g. ENG-101.")
    status: Literal["todo", "in_progress", "blocked", "in_review", "done"]
    blocked_reason: str = Field(default="", max_length=500, description="Required when status is blocked.")
    source_message_id: int = Field(description="The message where an engineer or PM reported this status.")


@tool("update_ticket", """
Record a ticket status that a person reported in this case (cite their message). 'blocked' needs a reason and
alerts the PM; 'done' is refused while a dependency is not done. When every ticket is done the case moves to
validating automatically.
""", "ownership", UpdateTicketArgs)
def update_ticket(ctx: ToolContext, a: UpdateTicketArgs) -> dict:
    t = ctx.db.execute(select(Ticket).where(Ticket.key == a.ticket)).scalar_one_or_none()
    if not t or t.case_id != ctx.case.id:
        raise ToolError(f"{a.ticket} is not a ticket of this case.")
    msg = ctx.db.get(Message, a.source_message_id)
    if not msg or msg.case_id != ctx.case.id or msg.author_type != "user" or not msg.author \
            or msg.author.role not in ("engineer", "pm", "admin"):
        raise ToolError("Ticket status comes from an engineer or PM: cite their message in this case.")
    _guard(lifecycle.update_ticket, ctx.db, t, status=a.status, blocked_reason=a.blocked_reason,
           actor_name=f"{msg.author.name} (via agent)", actor_type="agent", emit=ctx.emit)
    return {"ticket": t.key, "status": t.status, "case_stage": ctx.case.stage}


class CloseCaseArgs(BaseModel):
    source_message_id: int = Field(description="The requester's message confirming the problem is solved.")
    summary: str = Field(min_length=10, max_length=1000,
                         description="What the problem was and how it was resolved (kept as precedent).")


@tool("close_case", """
Close the case after the requester confirmed it is solved (cite their message). The resolution becomes searchable
precedent for similar future cases.
""", "ownership", CloseCaseArgs)
def close_case(ctx: ToolContext, a: CloseCaseArgs) -> dict:
    msg = ctx.db.get(Message, a.source_message_id)
    if not msg or msg.case_id != ctx.case.id or msg.author_id != ctx.case.requester_id:
        raise ToolError("Only the requester can confirm it is solved: cite their own message.")
    _guard(lifecycle.close_case, ctx.db, ctx.case, summary=a.summary, outcome="confirmed",
           actor=ctx.case.requester, emit=ctx.emit)
    ctx.end_turn = "closed"
    return {"stage": ctx.case.stage}


class ReopenCaseArgs(BaseModel):
    reason: str = Field(min_length=5, max_length=600, description="What is still wrong, in the requester's words.")
    source_message_id: int = Field(description="The requester's message saying it is not solved.")


@tool("reopen_case", """
Reopen the case when the requester says the problem is not solved (cite their message). The reason is recorded as
a fact and the case returns to investigating (bug / config) or product (feature / enhancement).
""", "ownership", ReopenCaseArgs)
def reopen_case(ctx: ToolContext, a: ReopenCaseArgs) -> dict:
    msg = ctx.db.get(Message, a.source_message_id)
    if not msg or msg.case_id != ctx.case.id or msg.author_id != ctx.case.requester_id:
        raise ToolError("Reopen on the requester's word: cite their own message.")
    stage = _guard(lifecycle.reopen_case, ctx.db, ctx.case, reason=a.reason, actor=ctx.case.requester,
                   source_ref=f"message:{msg.id}", emit=ctx.emit)
    return {"stage": stage, "note": "Address not_solved_reason before anything else."}


class RememberArgs(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,40}$",
                     description="Stable snake_case key, e.g. systems_used, report_preference, centre, "
                                 "preferred_format, working_hours.")
    value: str = Field(min_length=1, max_length=300)
    source_message_id: int = Field(description="The requester's message that says it.")


@tool("remember_about_requester", """
Save a stable fact about the requester (not about this case) for future conversations: systems they use, report or
format preferences, their centre, recurring constraints. Shown in every later case of theirs so you never ask again.
Never store identifiers or sensitive personal details. Case-specific details go in record_fact instead.
""", "ownership", RememberArgs)
def remember_about_requester(ctx: ToolContext, a: RememberArgs) -> dict:
    return _guard(learning.remember, ctx.db, ctx.case, key=a.key, value=a.value,
                  source_message_id=a.source_message_id)
