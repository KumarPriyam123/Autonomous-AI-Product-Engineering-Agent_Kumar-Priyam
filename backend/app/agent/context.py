"""Context builder: turns structured case state into what the model sees.

Order matters: structured state first (summary, classification, facts, requester
profile, knowledge titles), transcript last. State is rebuilt from the database on
every model call, so a case survives restarts and long gaps and never depends on
the model remembering a long chat.

Token budgeting uses a cheap estimate (characters / 4). The state block has a fixed
cap per section; the transcript gets what is left, newest messages first.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..knowledge import search as ksearch
from ..llm.base import Turn
from ..models import Case, CaseFact, Evidence, FixAttempt, Hypothesis, Message, User
from . import learning, product, prompts
from .actions import current_classification


def est_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def _clip(text: str, max_chars: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= max_chars else text[: max_chars - 3] + "..."


@dataclass
class CaseContext:
    system: str
    turns: list[Turn]
    state_tokens: int
    transcript_tokens: int
    messages_included: int
    messages_total: int


def active_facts(db: Session, case_id: int) -> list[CaseFact]:
    return list(db.execute(
        select(CaseFact).where(CaseFact.case_id == case_id, CaseFact.status == "active").order_by(CaseFact.id)
    ).scalars())


def _requester_block(user: User) -> str:
    lines = [f"- name: {user.name}", f"- role: {user.role}", f"- team: {user.team or 'unknown'}"]
    if user.title:
        lines.append(f"- title: {user.title}")
    lines += learning.profile_lines(user)
    return "\n".join(lines)


def state_block(db: Session, case: Case, *, max_facts: int = 40) -> str:
    cls = current_classification(db, case.id)
    facts = active_facts(db, case.id)[-max_facts:]
    first_user = db.execute(
        select(Message).where(Message.case_id == case.id, Message.author_type == "user").order_by(Message.id).limit(1)
    ).scalar_one_or_none()

    parts = [
        "=== CASE STATE (authoritative; rebuilt from the database for every call) ===",
        f"Case {case.key}: {case.title}",
        f"Stage: {case.stage} | Type: {case.type} | Priority: {case.priority}",
        f"Spend so far: ${case.cost_usd:.4f}",
        "",
        "Summary:",
        _clip(case.summary, 1500) or "(none yet: write one with update_summary once you understand the request)",
        "",
        "Current classification:",
    ]
    if cls:
        parts.append(f"v{cls.version} {cls.label} (confidence {cls.confidence:.2f}, decided by {cls.decided_by}, "
                     f"trigger {cls.trigger}): {_clip(cls.rationale, 500)}")
    else:
        parts.append("(not classified yet)")

    parts += ["", "Known facts (key = value [source, confidence]):"]
    if facts:
        for f in facts:
            parts.append(f"- {f.key} = {_clip(f.value, 300)} [{f.source_type}, {f.confidence:.2f}]")
    else:
        parts.append("(none recorded yet)")

    parts += investigation_block(db, case)
    parts += product.state_lines(db, case)

    parts += ["", "Requester profile (already known: never ask for these):", _requester_block(case.requester)]

    query = " ".join(filter(None, [case.title, case.summary, first_user.content if first_user else ""]))
    hits = ksearch.search(db, query, limit=5)
    parts += ["", "Possibly relevant knowledge (titles only; use search_knowledge to read):"]
    if hits:
        for h in hits:
            flag = " [OUTDATED]" if h.outdated else ""
            parts.append(f"- #{h.item.id} [{h.item.kind}, authority {h.item.authority}]{flag} {h.item.title}")
    else:
        parts.append("(no obvious matches)")
    lessons = learning.lessons_for(db, query, limit=3)
    if lessons:
        parts += ["", "Lessons from past human feedback (apply when relevant; current rules win):"]
        parts += [f"- L{h.item.id}: {learning.lesson_gist(h.item)}" for h in lessons]
    if case.reopen_count:
        parts += ["", f"REOPENED {case.reopen_count}x: the requester said it was not solved. Address the "
                      "not_solved_reason fact first."]
    parts.append("=== END CASE STATE ===")
    return "\n".join(parts)


def investigation_block(db: Session, case: Case, *, max_evidence: int = 25) -> list[str]:
    """Hypotheses, evidence and fix attempts, so a later run continues where the last one stopped."""
    hyps = list(db.execute(select(Hypothesis).where(Hypothesis.case_id == case.id).order_by(Hypothesis.rank,
                                                                                            Hypothesis.id)).scalars())
    ev = list(db.execute(select(Evidence).where(Evidence.case_id == case.id).order_by(Evidence.id)).scalars())
    fixes = list(db.execute(select(FixAttempt).where(FixAttempt.case_id == case.id)
                            .order_by(FixAttempt.attempt_no)).scalars())
    if not (hyps or ev or fixes):
        return []
    out = ["", "Hypotheses (id, status, evidence for / against):"]
    out += [f"- H{h.id} [{h.status}] {_clip(h.statement, 200)} (for {h.evidence_for or '-'}, against "
            f"{h.evidence_against or '-'})" for h in hyps] or ["(none yet)"]
    out += ["", f"Evidence collected ({len(ev)}; newest last; cite by id):"]
    if len(ev) > max_evidence:
        out.append(f"({len(ev) - max_evidence} older items omitted)")
    out += [f"- E{e.id} {e.tool}: {_clip(e.summary, 220)}" for e in ev[-max_evidence:]] or ["(none yet)"]
    if fixes:
        out += ["", "Fix attempts:"]
        for f in fixes:
            summ = f.edits[0].get("summary", "") if f.edits else ""
            res = "untested" if f.test_passed is None else ("tests passed" if f.test_passed else "tests failed")
            out.append(f"- attempt {f.attempt_no} (id {f.id}) [{f.status}, {res}] {_clip(summ, 160)}"
                       + (f" PR: {f.pr_url}" if f.pr_url else ""))
    return out


def build_system(db: Session, case: Case) -> tuple[str, int]:
    block = state_block(db, case)
    return prompts.stage_prompt(case.stage) + "\n\n" + block, est_tokens(block)


def _render_message(m: Message) -> tuple[str, str]:
    """Return (role, text) for one stored message."""
    if m.author_type == "agent":
        text = m.content
        qs = (m.meta or {}).get("questions")
        if qs:
            keys = ", ".join(q.get("fact_key", "") for q in qs if q.get("fact_key"))
            text += f"\n[asked for: {keys}]" if keys else ""
        return "model", text
    if m.author_type == "system":
        meta = m.meta or {}
        kind = meta.get("kind", "event")
        text = f"[system event: {kind}] {m.content}"
        if kind == "classification":
            who = meta.get("actor_name") or meta.get("decided_by", "agent")
            text += f" (by {who}, trigger {meta.get('trigger')}): {meta.get('rationale', '')}"
        elif kind == "conflict_resolved":
            text += f" Decision now agreed on {meta.get('topic')}: \"{meta.get('statement', '')}\". " \
                    f"Reason: {meta.get('rationale', '')}"
        elif kind == "approval_decided" and meta.get("reason"):
            text += f" Reason: {meta.get('reason')}"
        return "user", text
    who = m.author
    label = f"{who.name} ({who.role}, {who.team})" if who else "user"
    return "user", f"[{label}, message #{m.id}]\n{m.content}"


def build_transcript(db: Session, case: Case, *, token_budget: int, max_messages: int,
                     trigger: str = "message") -> tuple[list[Turn], int, int, int]:
    msgs = list(db.execute(
        select(Message).where(Message.case_id == case.id).order_by(Message.id.desc()).limit(max_messages * 2)
    ).scalars())
    total = db.execute(select(Message.id).where(Message.case_id == case.id)).all()
    picked: list[tuple[str, str]] = []
    used = 0
    for m in msgs:  # newest first
        role, text = _render_message(m)
        text = _clip(text, 4000)
        cost = est_tokens(text)
        if picked and (used + cost > token_budget or len(picked) >= max_messages):
            break
        picked.append((role, text))
        used += cost
    picked.reverse()
    omitted = len(total) - len(picked)

    turns: list[Turn] = []
    if omitted > 0:
        turns.append(Turn(role="user", text=f"[{omitted} earlier messages omitted; their content is reflected in "
                                             "the summary and facts above]"))
    for role, text in picked:
        if turns and turns[-1].role == role:  # providers prefer alternating roles
            turns[-1].text += "\n\n" + text
        else:
            turns.append(Turn(role=role, text=text))
    if not turns or turns[-1].role != "user":
        turns.append(Turn(role="user", text=prompts.NO_NEW_MESSAGE.format(trigger=trigger)))
    return turns, used, len(picked), len(total)


def build(db: Session, case: Case, trigger: str = "message") -> CaseContext:
    s = get_settings()
    system, state_tokens = build_system(db, case)
    remaining = max(1000, s.context_token_budget - est_tokens(system))
    turns, used, n, total = build_transcript(db, case, token_budget=remaining,
                                             max_messages=s.context_max_messages, trigger=trigger)
    return CaseContext(system, turns, state_tokens, used, n, total)


def preview(obj: object, limit: int = 600) -> str:
    text = obj if isinstance(obj, str) else json.dumps(obj, default=str, ensure_ascii=False)
    return _clip(text, limit)
