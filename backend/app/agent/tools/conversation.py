"""Conversation tools: talking to people and keeping case state current."""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select

from ...core import audit
from ...knowledge.search import tokens
from ...models import CaseFact, Message
from .. import actions
from .registry import ToolContext, ToolError, tool

FACT_KEY = r"^[a-z][a-z0-9_.]{1,79}$"

# A question is redundant when the fact it targets is already known with at least this confidence.
KNOWN_CONFIDENCE = 0.6
# Or when it closely repeats a question already asked (and answered) on this case.
SIMILAR_QUESTION = 0.75


class Question(BaseModel):
    text: str = Field(min_length=5, max_length=400, description="The question, in the requester's own terms.")
    fact_key: str = Field(pattern=FACT_KEY, description="snake_case key of the fact this question fills, "
                                                         "e.g. expected_value, affected_screen, since_when.")
    why: str = Field(default="", max_length=200, description="Short reason shown to the requester.")
    options: list[str] = Field(default_factory=list, max_length=4,
                               description="Optional 2-4 short likely answers, shown as quick replies.")


class AskUserArgs(BaseModel):
    questions: list[Question] = Field(min_length=1, max_length=2, description="One or two questions (max 2).")
    preamble: str = Field(default="", max_length=600,
                          description="Optional one or two sentences before the questions: what you understood "
                                      "or already checked.")


def _similar(a: str, b: str) -> float:
    ta, tb = set(tokens(a)), set(tokens(b))
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def _redundancy(ctx: ToolContext, q: Question) -> str | None:
    fact = ctx.db.execute(
        select(CaseFact).where(CaseFact.case_id == ctx.case.id, CaseFact.key == q.fact_key,
                               CaseFact.status == "active")
    ).scalar_one_or_none()
    if fact and fact.confidence >= KNOWN_CONFIDENCE:
        return (f"'{q.fact_key}' is already known: \"{fact.value}\" (confidence {fact.confidence:.2f}, "
                f"source {fact.source_type}). Use it instead of asking.")
    profile = ctx.case.requester
    remembered = (profile.profile or {}).get(q.fact_key)
    if remembered:
        val = remembered.get("value") if isinstance(remembered, dict) else remembered
        return f"The requester profile already remembers {q.fact_key} = {val!r}. Use it instead of asking."
    if q.fact_key in {"team", "requester_team", "department", "role", "requester_role"}:
        return f"The requester profile already says team = {profile.team!r}, role = {profile.role!r}."

    msgs = list(ctx.db.execute(
        select(Message).where(Message.case_id == ctx.case.id).order_by(Message.id)
    ).scalars())
    for i, m in enumerate(msgs):
        if m.author_type != "agent":
            continue
        for prev in (m.meta or {}).get("questions", []):
            same_key = prev.get("fact_key") == q.fact_key
            close = _similar(prev.get("text", ""), q.text) >= SIMILAR_QUESTION
            if not (same_key or close):
                continue
            reply = next((x for x in msgs[i + 1:] if x.author_type == "user"), None)
            if reply is not None:
                return (f"You already asked this in message #{m.id} (\"{prev.get('text', '')}\") and the requester "
                        f"replied in message #{reply.id}: \"{reply.content[:300]}\". Extract the answer with "
                        "record_fact, or ask a sharper follow-up about what is still unclear.")
    return None


@tool("ask_user", """
Ask the requester one or two questions and end your turn until they reply. Only ask for information no tool,
fact or profile field can give you. Each question must name the fact_key it fills. Redundant questions (already
known or already asked and answered) are rejected.
""", "conversation", AskUserArgs)
def ask_user(ctx: ToolContext, args: AskUserArgs) -> dict:
    problems = [p for q in args.questions if (p := _redundancy(ctx, q))]
    if problems:
        raise ToolError("Redundant question blocked. " + " ".join(problems))
    lines = []
    if args.preamble.strip():
        lines.append(args.preamble.strip())
        lines.append("")
    if len(args.questions) == 1:
        lines.append(args.questions[0].text.strip())
    else:
        lines += [f"{i}. {q.text.strip()}" for i, q in enumerate(args.questions, 1)]
    meta = {"kind": "question", "questions": [q.model_dump() for q in args.questions]}
    msg = actions.post_message(ctx.db, ctx.case, "\n".join(lines), meta=meta, emit=ctx.emit)
    audit.record(ctx.db, action="agent.ask_user", actor_type="agent", case_id=ctx.case.id,
                 payload={"message_id": msg.id, "fact_keys": [q.fact_key for q in args.questions]})
    ctx.end_turn = "ask_user"
    return {"posted_message_id": msg.id, "status": "waiting for the requester's reply"}


class RecordFactArgs(BaseModel):
    key: str = Field(pattern=FACT_KEY, description="Stable snake_case key, e.g. expected_value, since_when.")
    value: str = Field(min_length=1, max_length=1000)
    confidence: float = Field(ge=0, le=1, description="0-1. Stated directly by the requester ~0.9; inferred ~0.5.")
    source_type: Literal["message", "evidence", "knowledge", "profile", "inference"] = "message"
    source_ref: str = Field(default="", max_length=64, description="e.g. message id, evidence id, knowledge id.")


@tool("record_fact", """
Record one fact about the case with its source and confidence. A fact with the same key replaces the previous
one (which is kept in history). Call it as soon as you learn something.
""", "conversation", RecordFactArgs)
def record_fact(ctx: ToolContext, args: RecordFactArgs) -> dict:
    fact, prev = actions.record_fact(ctx.db, ctx.case, key=args.key, value=args.value,
                                     confidence=args.confidence, source_type=args.source_type,
                                     source_ref=args.source_ref)
    ctx.emit("case.updated", actions.case_payload(ctx.case))
    out = {"fact_id": fact.id, "key": fact.key}
    if prev:
        out["replaced"] = {"fact_id": prev.id, "old_value": prev.value}
    return out


class UpdateSummaryArgs(BaseModel):
    summary: str = Field(min_length=10, max_length=1500,
                         description="Rolling summary: the request, what is known, open questions, next step.")
    title: str = Field(default="", max_length=120,
                       description="Optional sharper case title in plain words (leave empty to keep).")


@tool("update_summary", """
Replace the case's rolling summary (and optionally sharpen its title). Later turns read this summary instead of
the whole transcript, so keep it complete and current.
""", "conversation", UpdateSummaryArgs)
def update_summary(ctx: ToolContext, args: UpdateSummaryArgs) -> dict:
    ctx.case.summary = args.summary.strip()
    if args.title.strip():
        ctx.case.title = re.sub(r"\s+", " ", args.title.strip())
    ctx.emit("case.updated", actions.case_payload(ctx.case))
    return {"ok": True, "title": ctx.case.title}


class NotifyArgs(BaseModel):
    role: Literal["requester", "pm", "engineer", "approver", "compliance", "admin"] = Field(
        description="Who to notify. 'requester' means this case's requester only.")
    title: str = Field(min_length=3, max_length=200)
    body: str = Field(default="", max_length=1000)


@tool("notify", """
Send an in-app notification (the only outbound channel) to this case's requester or to everyone in a role.
Use it to bring a stakeholder in; do not use it for chat replies.
""", "conversation", NotifyArgs)
def notify(ctx: ToolContext, args: NotifyArgs) -> dict:
    if args.role == "requester":
        actions.notify_user(ctx.db, ctx.case, ctx.case.requester_id, kind="agent", title=args.title, body=args.body)
        n = 1
    else:
        n = actions.notify_role(ctx.db, ctx.case, args.role, kind="agent", title=args.title, body=args.body)
    audit.record(ctx.db, action="agent.notify", actor_type="agent", case_id=ctx.case.id,
                 payload={"role": args.role, "title": args.title, "recipients": n})
    return {"notified": n}
