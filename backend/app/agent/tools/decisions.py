"""Decision tools: classification, escalation, duplicates, knowledge lookup."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select

from ...knowledge import search as ksearch
from ...models import Case, Evidence
from .. import actions
from .registry import ToolContext, ToolError, tool


class SetClassificationArgs(BaseModel):
    label: Literal["bug", "feature", "enhancement", "config", "duplicate"]
    confidence: float = Field(ge=0, le=1)
    rationale: str = Field(min_length=10, max_length=1200,
                           description="Why this label, citing the facts / evidence that support it.")
    sufficiency: str = Field(min_length=10, max_length=800,
                             description="What is known, what is still unknown, and why that is enough to proceed.")
    trigger: Literal["initial", "new_fact", "evidence", "user_correction"] = Field(
        default="initial", description="What prompted this (re)classification.")
    alt_label: Literal["", "bug", "feature", "enhancement", "config", "duplicate"] = Field(
        default="", description="The runner-up label, if any.")
    evidence_ids: list[int] = Field(default_factory=list)
    duplicate_of: str = Field(default="", description="Case key (e.g. CR-1002) when label is duplicate.")


@tool("set_classification", """
Classify (or reclassify) the case. Creates a new versioned classification; earlier versions stay in history.
Moves the case to the next stage (bug/config -> investigating, feature/enhancement -> product,
duplicate -> validating). Reclassify whenever new facts or evidence change the picture.
""", "decisions", SetClassificationArgs)
def set_classification(ctx: ToolContext, args: SetClassificationArgs) -> dict:
    cur = actions.current_classification(ctx.db, ctx.case.id)
    if cur and cur.label == args.label and args.trigger == "initial":
        raise ToolError(f"The case is already classified as {cur.label} (v{cur.version}). Only reclassify when "
                         "something changed, with trigger new_fact / evidence / user_correction.")
    if cur and cur.decided_by == "human" and args.label != cur.label and args.trigger != "evidence":
        raise ToolError(f"A human ({cur.trigger}) set this case to {cur.label}. Only override that with new "
                         "evidence (trigger 'evidence'), and explain the evidence in the rationale.")
    if args.evidence_ids:
        known = set(ctx.db.execute(select(Evidence.id).where(Evidence.case_id == ctx.case.id)).scalars())
        missing = [e for e in args.evidence_ids if e not in known]
        if missing:
            raise ToolError(f"Unknown evidence ids for this case: {missing}")
    if args.label == "duplicate":
        dup = ctx.db.execute(select(Case).where(Case.key == args.duplicate_of)).scalar_one_or_none()
        if not dup or dup.id == ctx.case.id:
            raise ToolError("label 'duplicate' needs duplicate_of = the key of another existing case.")
        ctx.case.duplicate_of_id = dup.id

    row, prev = actions.classify(
        ctx.db, ctx.case, label=args.label, confidence=args.confidence, rationale=args.rationale,
        trigger=args.trigger, decided_by="agent", alt_label=args.alt_label, evidence_ids=args.evidence_ids,
        sufficiency=args.sufficiency, emit=ctx.emit,
    )
    actions.record_fact(ctx.db, ctx.case, key="sufficiency", value=args.sufficiency, confidence=args.confidence,
                        source_type="inference", source_ref=f"classification:{row.id}")
    return {"classification_id": row.id, "version": row.version, "label": row.label,
            "previous_label": prev.label if prev else None, "stage": ctx.case.stage}


class EscalateArgs(BaseModel):
    reason: str = Field(min_length=5, max_length=300, description="Why a human is needed now.")
    to_role: Literal["engineer", "pm", "compliance", "approver", "admin"]
    report: str = Field(min_length=20, max_length=3000,
                        description="Message to the requester and the human owner: what is known, what was tried, "
                                    "what is needed. Markdown allowed.")


@tool("escalate", """
Hand the case to a human owner (engineer, PM, compliance, approver or admin) with a clear report and end your
turn. Use it when you are stuck, out of budget, or the next step needs a human decision.
""", "decisions", EscalateArgs)
def escalate(ctx: ToolContext, args: EscalateArgs) -> dict:
    msg = actions.escalate(ctx.db, ctx.case, reason=args.reason, to_role=args.to_role, message=args.report,
                           emit=ctx.emit)
    ctx.end_turn = "escalated"
    return {"posted_message_id": msg.id, "stage": ctx.case.stage}


class FindSimilarArgs(BaseModel):
    query: str = Field(min_length=3, max_length=300, description="Symptom keywords, e.g. 'dashboard total wrong'.")


@tool("find_similar_cases", """
Find existing cases and resolved past cases that look like this one (keyword match). Use early to spot duplicates
and reuse earlier findings.
""", "decisions", FindSimilarArgs)
def find_similar_cases(ctx: ToolContext, args: FindSimilarArgs) -> dict:
    q = set(ksearch.tokens(args.query))
    results = []
    for c in ctx.db.execute(select(Case).where(Case.id != ctx.case.id)).scalars():
        words = set(ksearch.tokens(f"{c.title} {c.summary}"))
        overlap = len(q & words)
        if overlap:
            results.append({"key": c.key, "title": c.title, "type": c.type, "stage": c.stage,
                            "summary": c.summary[:300], "score": round(overlap / max(1, len(q)), 2)})
    results.sort(key=lambda r: r["score"], reverse=True)
    past = [h.brief(400) for h in ksearch.search(ctx.db, args.query, kinds=["resolved_case"], limit=3)]
    return {"open_cases": results[:5], "resolved_cases": past}


class SearchKnowledgeArgs(BaseModel):
    query: str = Field(min_length=2, max_length=300)
    kinds: list[Literal["doc", "business_rule", "resolved_case", "prd", "lesson"]] = Field(default_factory=list)


@tool("search_knowledge", """
Search the organisation's knowledge base (business rules, docs, PRDs, resolved cases, lessons). Results carry
authority (0-100) and validity; an item marked outdated must not be preferred over a current one.
""", "knowledge", SearchKnowledgeArgs)
def search_knowledge(ctx: ToolContext, args: SearchKnowledgeArgs) -> dict:
    hits = ksearch.search(ctx.db, args.query, kinds=list(args.kinds) or None, limit=5)
    return {"results": [h.brief() for h in hits], "count": len(hits)}
