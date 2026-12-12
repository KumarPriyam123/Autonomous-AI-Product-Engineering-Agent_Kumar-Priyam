"""Product requirement management: PRD versions, decisions, conflicts, approvals, tickets.

Shared by the agent's product tools and the human endpoints (conflict resolution,
approval decisions), so both write the same rows, audit entries and live events.

Rules enforced here, in code, whatever the model says:
- An agreed decision is binding. New input that contradicts it becomes a *conflict*;
  the agreed decision stays active until a PM or approver resolves the conflict.
- A decision can only be "agreed" when a person with the standing to agree it (the
  case requester, a PM or an approver) said so in a message on the case. Anything the
  agent suggests on its own stays "proposed".
- A PRD version is rebuilt from the decision table every time: agreed decisions become
  requirements, proposed ones are listed separately, open conflicts are shown. Earlier
  versions are never edited, and an approved version stays approved (it is the
  signed record) even when a newer draft exists.
- A PRD cannot be sent for approval with open conflicts, without agreed requirements,
  acceptance criteria or a measurable success metric. Tickets need an approved PRD.
"""
from __future__ import annotations

import difflib
import re
from collections.abc import Callable
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core import audit
from ..models import PRD, Approval, Case, CaseParticipant, Conflict, Decision, Message, Ticket, User, utcnow
from . import actions

Emit = Callable[[str, dict[str, Any]], None]

# Who can agree a decision by saying so on the case (besides the case's requester).
AGREEING_ROLES = {"pm", "approver", "admin"}

# Narrative sections the agent writes; carried over from the previous version when omitted.
TEXT_SECTIONS = ["problem", "affected_users", "current_workaround", "impact"]
LIST_SECTIONS = ["success_metrics", "existing_capabilities", "acceptance_criteria", "edge_cases", "dependencies",
                 "open_questions", "out_of_scope"]

SECTION_TITLES = {
    "problem": "Problem",
    "affected_users": "Affected users",
    "current_workaround": "Current workaround",
    "impact": "Impact",
    "success_metrics": "Success metrics",
    "requirements": "Requirements (agreed)",
    "proposed": "Proposed, not yet agreed",
    "conflicts": "Open conflicts",
    "alternatives": "Alternatives considered",
    "existing_capabilities": "Existing capabilities",
    "acceptance_criteria": "Acceptance criteria",
    "edge_cases": "Edge cases",
    "dependencies": "Dependencies",
    "open_questions": "Open questions",
    "out_of_scope": "Out of scope",
}
SECTION_ORDER = list(SECTION_TITLES)


# --------------------------------------------------------------------------- queries
def decisions(db: Session, case_id: int, *, status: str | None = None) -> list[Decision]:
    q = select(Decision).where(Decision.case_id == case_id)
    if status:
        q = q.where(Decision.status == status)
    return list(db.execute(q.order_by(Decision.id)).scalars())


def agreed_on(db: Session, case_id: int, topic: str) -> Decision | None:
    return db.execute(select(Decision).where(Decision.case_id == case_id, Decision.topic == topic,
                                             Decision.status == "agreed").order_by(Decision.id.desc())
                      .limit(1)).scalar_one_or_none()


def open_conflicts(db: Session, case_id: int) -> list[Conflict]:
    return list(db.execute(select(Conflict).where(Conflict.case_id == case_id, Conflict.status == "open")
                           .order_by(Conflict.id)).scalars())


def prds(db: Session, case_id: int) -> list[PRD]:
    return list(db.execute(select(PRD).where(PRD.case_id == case_id).order_by(PRD.version)).scalars())


def latest_prd(db: Session, case_id: int) -> PRD | None:
    return db.execute(select(PRD).where(PRD.case_id == case_id).order_by(PRD.version.desc()).limit(1)
                      ).scalar_one_or_none()


def approved_prd(db: Session, case_id: int) -> PRD | None:
    return db.execute(select(PRD).where(PRD.case_id == case_id, PRD.status == "approved")
                      .order_by(PRD.version.desc()).limit(1)).scalar_one_or_none()


def tickets(db: Session, case_id: int) -> list[Ticket]:
    return list(db.execute(select(Ticket).where(Ticket.case_id == case_id).order_by(Ticket.id)).scalars())


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _name(db: Session, user_id: int | None) -> str:
    if not user_id:
        return "the agent"
    u = db.get(User, user_id)
    return u.name if u else f"user {user_id}"


def _user_label(db: Session, user_id: int | None) -> str:
    if not user_id:
        return "suggested by the agent"
    u = db.get(User, user_id)
    return f"{u.name} ({u.team})" if u else f"user {user_id}"


def emit_product(case: Case, emit: Emit | None, what: str) -> None:
    if emit:
        emit("product", {"case_id": case.id, "what": what})


# --------------------------------------------------------------------------- decisions
def check_source(db: Session, case: Case, message_id: int | None) -> Message:
    """The message a person stated something in. Raises ValueError with a reason the model can act on."""
    if not message_id:
        raise ValueError("source_message_id is required: cite the message where the person said it.")
    msg = db.get(Message, message_id)
    if not msg or msg.case_id != case.id:
        raise ValueError(f"Message #{message_id} is not on this case.")
    if msg.author_type != "user" or not msg.author_id:
        raise ValueError(f"Message #{message_id} was not written by a person, so it cannot be the source.")
    return msg


def can_agree(db: Session, case: Case, user_id: int) -> bool:
    if user_id == case.requester_id:
        return True
    u = db.get(User, user_id)
    return bool(u and u.role in AGREEING_ROLES)


def add_decision(db: Session, case: Case, *, topic: str, statement: str, status: str, rationale: str = "",
                 source_message_id: int | None = None, actor: str = "agent",
                 emit: Emit | None = None) -> tuple[Decision, Decision | None]:
    """Record a proposed or agreed decision. Contradicting an agreed one raises ValueError (use a conflict)."""
    agreed = agreed_on(db, case.id, topic)
    if agreed:
        if _norm(agreed.statement) == _norm(statement):
            raise ValueError(f"D{agreed.id} on '{topic}' already says this and is agreed.")
        raise ValueError(
            f"'{topic}' already has an agreed decision D{agreed.id}: \"{agreed.statement}\" (from "
            f"{_user_label(db, agreed.source_user_id)}). A different statement contradicts it: call raise_conflict "
            "so a PM or approver decides. Agreed decisions are never overwritten.")
    source_user = None
    if source_message_id:
        msg = check_source(db, case, source_message_id)
        source_user = msg.author_id
    if status == "agreed":
        if not source_user:
            raise ValueError("Only a person can agree a decision. Keep it 'proposed', or cite the message "
                             "(source_message_id) where the requester, a PM or an approver agreed it.")
        if not can_agree(db, case, source_user):
            raise ValueError(f"{_user_label(db, source_user)} cannot agree decisions on this case on their own "
                             "(only the requester, a PM or an approver can). Record it as 'proposed'.")
    prev = db.execute(select(Decision).where(Decision.case_id == case.id, Decision.topic == topic,
                                             Decision.status == "proposed").order_by(Decision.id.desc())
                      .limit(1)).scalar_one_or_none()
    if prev and status == "proposed" and _norm(prev.statement) == _norm(statement):
        raise ValueError(f"D{prev.id} on '{topic}' is already proposed with this statement.")
    if prev and any(c.decision_b_id == prev.id for c in open_conflicts(db, case.id)):
        prev = None  # a proposal under an open conflict is decided by the conflict, not replaced here
    row = Decision(case_id=case.id, topic=topic, statement=statement.strip(), status=status,
                   source_user_id=source_user, source_message_id=source_message_id,
                   supersedes_id=prev.id if prev else None, rationale=rationale.strip())
    db.add(row)
    db.flush()
    if prev:
        prev.status = "superseded"
    audit.record(db, action=f"decision.{status}", actor_type=actor, case_id=case.id,
                 payload={"decision_id": row.id, "topic": topic, "statement": statement[:300],
                          "source_user_id": source_user, "supersedes": prev.id if prev else None})
    emit_product(case, emit, "decision")
    return row, prev


# --------------------------------------------------------------------------- conflicts
def raise_conflict(db: Session, case: Case, *, topic: str, new_statement: str, source_message_id: int,
                   summary: str, suggestion: str = "", emit: Emit | None = None) -> tuple[Conflict, Decision]:
    agreed = agreed_on(db, case.id, topic)
    if not agreed:
        raise ValueError(f"There is no agreed decision on '{topic}', so nothing to conflict with. Use "
                         "propose_decision instead (agreed topics are listed in the case state).")
    if _norm(agreed.statement) == _norm(new_statement):
        raise ValueError(f"That is what the agreed decision D{agreed.id} already says; no conflict.")
    msg = check_source(db, case, source_message_id)
    for c in open_conflicts(db, case.id):
        other = db.get(Decision, c.decision_b_id)
        if c.topic == topic and other and _norm(other.statement) == _norm(new_statement):
            raise ValueError(f"Conflict C{c.id} on '{topic}' already records this input.")
    new = Decision(case_id=case.id, topic=topic, statement=new_statement.strip(), status="proposed",
                   source_user_id=msg.author_id, source_message_id=msg.id,
                   rationale="Raised as a conflict with an agreed decision.")
    db.add(new)
    db.flush()
    conflict = Conflict(case_id=case.id, topic=topic, decision_a_id=agreed.id, decision_b_id=new.id,
                        summary=summary.strip(), suggestion=suggestion.strip())
    db.add(conflict)
    db.flush()

    # Bring the deciders and both sides in.
    for uid in {agreed.source_user_id, msg.author_id} - {None, case.requester_id}:
        _ensure_participant(db, case, uid, "stakeholder")
    title = f"{case.key}: conflicting requirement on {topic}"
    body = f"Agreed: {agreed.statement}\nNew input from {_name(db, msg.author_id)}: {new_statement}"
    n = actions.notify_role(db, case, "pm", kind="conflict", title=title, body=body)
    n += actions.notify_role(db, case, "approver", kind="conflict", title=title, body=body)
    if agreed.source_user_id and agreed.source_user_id != msg.author_id:
        actions.notify_user(db, case, agreed.source_user_id, kind="conflict", title=title, body=body)

    actions.post_message(db, case, summary.strip(), meta={
        "kind": "conflict", "conflict_id": conflict.id, "topic": topic,
        "existing": {"id": agreed.id, "statement": agreed.statement, "by": _user_label(db, agreed.source_user_id)},
        "incoming": {"id": new.id, "statement": new.statement, "by": _user_label(db, msg.author_id)},
        "suggestion": conflict.suggestion, "notified": n,
    }, emit=emit)
    audit.record(db, action="conflict.raised", actor_type="agent", case_id=case.id,
                 payload={"conflict_id": conflict.id, "topic": topic, "agreed": agreed.id, "incoming": new.id})
    emit_product(case, emit, "conflict")
    return conflict, new


def resolve_conflict(db: Session, conflict: Conflict, user: User, *, outcome: str, rationale: str,
                     statement: str = "", emit: Emit | None = None) -> Decision:
    """A PM / approver decides. Nothing is deleted: losing decisions become superseded or rejected."""
    if conflict.status != "open":
        raise ValueError("This conflict is already resolved.")
    case = db.get(Case, conflict.case_id)
    a = db.get(Decision, conflict.decision_a_id)
    b = db.get(Decision, conflict.decision_b_id)
    if outcome == "keep_existing":
        b.status = "rejected"
        winner = a
    elif outcome == "accept_new":
        a.status = "superseded"
        b.status, b.supersedes_id, b.approved_by = "agreed", a.id, user.id
        winner = b
    elif outcome == "combine":
        if len(statement.strip()) < 5:
            raise ValueError("A combined decision needs its statement.")
        a.status, b.status = "superseded", "rejected"
        winner = Decision(case_id=case.id, topic=conflict.topic, statement=statement.strip(), status="agreed",
                          source_user_id=user.id, approved_by=user.id, supersedes_id=a.id,
                          rationale=rationale.strip())
        db.add(winner)
        db.flush()
    else:
        raise ValueError(f"Unknown outcome '{outcome}'.")
    conflict.status, conflict.outcome, conflict.resolution = "resolved", outcome, rationale.strip()
    conflict.resolved_by, conflict.resolved_at, conflict.winning_decision_id = user.id, utcnow(), winner.id

    label = {"keep_existing": "kept the agreed decision", "accept_new": "accepted the new input",
             "combine": "agreed a combined decision"}[outcome]
    actions.post_message(db, case, f"{user.name} resolved the conflict on **{conflict.topic}**: {label}.",
                         author_type="system", meta={
                             "kind": "conflict_resolved", "conflict_id": conflict.id, "topic": conflict.topic,
                             "outcome": outcome, "statement": winner.statement, "rationale": rationale.strip(),
                             "actor_name": user.name, "winning_decision_id": winner.id}, emit=emit)
    for uid in {a.source_user_id, b.source_user_id, case.requester_id} - {None, user.id}:
        actions.notify_user(db, case, uid, kind="conflict", title=f"{case.key}: conflict on {conflict.topic} resolved",
                            body=f"{user.name} {label}: {winner.statement}")
    audit.record(db, action="conflict.resolved", actor_type="user", actor_id=user.id, case_id=case.id,
                 payload={"conflict_id": conflict.id, "outcome": outcome, "winner": winner.id,
                          "rationale": rationale[:500]})
    emit_product(case, emit, "conflict")
    return winner


def _ensure_participant(db: Session, case: Case, user_id: int, role: str) -> None:
    exists = db.execute(select(CaseParticipant).where(CaseParticipant.case_id == case.id,
                                                      CaseParticipant.user_id == user_id)).scalar_one_or_none()
    if not exists:
        db.add(CaseParticipant(case_id=case.id, user_id=user_id, role_on_case=role))
        db.flush()


# --------------------------------------------------------------------------- PRD
def _decision_item(db: Session, d: Decision) -> dict[str, Any]:
    return {"decision_id": d.id, "topic": d.topic, "statement": d.statement,
            "source": _user_label(db, d.source_user_id), "rationale": d.rationale}


def build_prd_version(db: Session, case: Case, *, title: str = "", sections: dict[str, Any],
                      change_summary: str, actor: str = "agent", emit: Emit | None = None) -> PRD:
    """New PRD version: narrative from ``sections`` (or carried over), requirements from the decision table."""
    prev = latest_prd(db, case.id)
    old = dict(prev.body) if prev else {}
    body: dict[str, Any] = {}
    for key in TEXT_SECTIONS:
        val = sections.get(key)
        body[key] = (val.strip() if isinstance(val, str) and val.strip() else old.get(key, ""))
    for key in LIST_SECTIONS + ["alternatives"]:
        # A list that is passed replaces the old one (an empty list clears it); an omitted one carries over.
        body[key] = list(sections[key] or []) if key in sections else list(old.get(key, []))
    if not prev and not (body["problem"] and body["affected_users"]):
        raise ValueError("The first PRD version needs the problem and the affected users. Establish those first.")

    body["requirements"] = [_decision_item(db, d) for d in decisions(db, case.id, status="agreed")]
    under_conflict = {c.decision_b_id for c in open_conflicts(db, case.id)}
    body["proposed"] = [_decision_item(db, d) for d in decisions(db, case.id, status="proposed")
                        if d.id not in under_conflict]
    body["conflicts"] = []
    for c in open_conflicts(db, case.id):
        a, b = db.get(Decision, c.decision_a_id), db.get(Decision, c.decision_b_id)
        body["conflicts"].append({"conflict_id": c.id, "topic": c.topic, "agreed": a.statement,
                                  "agreed_by": _user_label(db, a.source_user_id), "incoming": b.statement,
                                  "incoming_by": _user_label(db, b.source_user_id), "suggestion": c.suggestion})
    signed = approved_prd(db, case.id)
    body["change_summary"] = change_summary.strip()
    body["requirements_changed_since_approval"] = (
        None if not signed else
        sorted(r["decision_id"] for r in body["requirements"])
        != sorted(r["decision_id"] for r in signed.body.get("requirements", [])))

    row = PRD(case_id=case.id, version=(prev.version + 1) if prev else 1,
              title=(title.strip() or (prev.title if prev else case.title)), body=body, status="draft")
    db.add(row)
    db.flush()
    if prev and prev.status in ("draft", "in_review", "changes_requested"):
        prev.status = "superseded"
    # A pending approval for an older version no longer matches what would be approved.
    for appr in db.execute(select(Approval).where(Approval.case_id == case.id, Approval.kind == "prd",
                                                  Approval.status == "pending")).scalars():
        appr.status, appr.reason = "expired", f"Superseded by PRD v{row.version}"
    audit.record(db, action="prd.version", actor_type=actor, case_id=case.id,
                 payload={"prd_id": row.id, "version": row.version, "change": change_summary[:300],
                          "requirements": len(body["requirements"]), "proposed": len(body["proposed"]),
                          "conflicts": len(body["conflicts"])})
    emit_product(case, emit, "prd")
    return row


def approval_blockers(db: Session, case: Case, prd: PRD | None) -> list[str]:
    if not prd:
        return ["there is no PRD yet (write one with update_prd)"]
    out = []
    if prd.status == "approved":
        out.append(f"PRD v{prd.version} is already approved")
    if open_conflicts(db, case.id):
        out.append(f"{len(open_conflicts(db, case.id))} conflict(s) are still open; a PM or approver must resolve "
                   "them first")
    body = prd.body or {}
    if not body.get("requirements"):
        out.append("it has no agreed requirements (proposed items need a stakeholder's agreement)")
    if not body.get("success_metrics"):
        out.append("it has no measurable success metric")
    if not body.get("acceptance_criteria"):
        out.append("it has no acceptance criteria")
    latest = latest_prd(db, case.id)
    if latest and latest.id != prd.id:
        out.append(f"v{prd.version} is not the latest version (v{latest.version} is)")
    return out


def request_prd_approval(db: Session, case: Case, *, summary: str, role: str = "approver",
                         emit: Emit | None = None) -> Approval:
    prd = latest_prd(db, case.id)
    blockers = approval_blockers(db, case, prd)
    if blockers:
        raise ValueError("Cannot request approval: " + "; ".join(blockers) + ".")
    appr = Approval(case_id=case.id, kind="prd", title=f"Approve PRD v{prd.version}: {prd.title}",
                    details={"prd_id": prd.id, "version": prd.version, "summary": summary.strip(),
                             "stage_before": case.stage},
                    requested_from_role=role)
    db.add(appr)
    db.flush()
    prd.status = "in_review"
    case.stage = "awaiting_approval"
    n = actions.notify_role(db, case, role, kind="approval", title=f"{case.key}: PRD v{prd.version} needs approval",
                            body=summary)
    actions.post_message(db, case, summary.strip(), meta={
        "kind": "approval_requested", "approval_id": appr.id, "approval_kind": "prd", "prd_version": prd.version,
        "role": role, "notified": n}, emit=emit)
    audit.record(db, action="approval.requested", actor_type="agent", case_id=case.id,
                 payload={"approval_id": appr.id, "kind": "prd", "prd_version": prd.version, "role": role})
    if emit:
        emit("case.updated", actions.case_payload(case))
    emit_product(case, emit, "approval")
    return appr


def can_decide(user: User, appr: Approval) -> bool:
    return user.role == "admin" or user.role == appr.requested_from_role


def decide_approval(db: Session, appr: Approval, user: User, *, approve: bool, reason: str,
                    emit: Emit | None = None) -> Approval:
    if appr.status != "pending":
        raise ValueError(f"This approval is already {appr.status}.")
    if not can_decide(user, appr):
        raise PermissionError(f"Only the {appr.requested_from_role} role can decide this approval.")
    case = db.get(Case, appr.case_id)
    if appr.kind == "prd":
        prd = db.get(PRD, (appr.details or {}).get("prd_id"))
        if approve and open_conflicts(db, case.id):
            raise ValueError("Resolve the open conflicts before approving this PRD.")
        if prd:
            if approve:
                prd.status, prd.approved_by, prd.approved_at = "approved", user.id, utcnow()
                for d in decisions(db, case.id, status="agreed"):
                    d.approved_by = d.approved_by or user.id
            else:
                prd.status = "changes_requested"
                actions.record_fact(db, case, key="prd_change_request", value=reason or "Changes requested",
                                    confidence=1.0, source_type="human", source_ref=f"approval:{appr.id}")
    appr.status = "approved" if approve else "rejected"
    appr.decided_by, appr.decided_at, appr.reason = user.id, utcnow(), reason.strip()
    if case.stage == "awaiting_approval":
        before = (appr.details or {}).get("stage_before")
        case.stage = before if before and before != "awaiting_approval" else "product"

    verb = "approved" if approve else "sent back"
    what = (f"PRD v{(appr.details or {}).get('version')}" if appr.kind == "prd"
            else f"the request to run {(appr.details or {}).get('tool', appr.kind)}")
    actions.post_message(db, case, f"{user.name} {verb} {what}.",
                         author_type="system", meta={
                             "kind": "approval_decided", "approval_id": appr.id, "approval_kind": appr.kind,
                             "decision": appr.status, "reason": appr.reason, "actor_name": user.name,
                             "prd_version": (appr.details or {}).get("version")}, emit=emit)
    actions.notify_user(db, case, case.requester_id, kind="approval", title=f"{case.key}: {appr.title} {verb}",
                        body=reason)
    audit.record(db, action=f"approval.{appr.status}", actor_type="user", actor_id=user.id, case_id=case.id,
                 payload={"approval_id": appr.id, "kind": appr.kind, "reason": reason[:500]})
    if emit:
        emit("case.updated", actions.case_payload(case))
    emit_product(case, emit, "approval")
    return appr


# --------------------------------------------------------------------------- tickets
def next_ticket_key(db: Session) -> str:
    n = db.execute(select(func.count(Ticket.id))).scalar() or 0
    return f"ENG-{101 + n}"


def create_ticket(db: Session, case: Case, *, title: str, description: str, acceptance_criteria: list[str],
                  depends_on: list[str], emit: Emit | None = None) -> Ticket:
    prd = approved_prd(db, case.id)
    if not prd:
        raise ValueError("Tickets are created from an approved PRD. Request approval first.")
    latest = latest_prd(db, case.id)
    if latest and latest.id != prd.id and latest.body.get("requirements_changed_since_approval"):
        raise ValueError(f"PRD v{latest.version} changes the agreed requirements and is not approved yet "
                         f"(v{prd.version} is). Get v{latest.version} approved before creating tickets for it.")
    if open_conflicts(db, case.id):
        raise ValueError("Conflicts are still open on this case; tickets would build on undecided requirements.")
    dep_ids = []
    for key in depends_on:
        t = db.execute(select(Ticket).where(Ticket.key == key)).scalar_one_or_none()
        if not t:
            raise ValueError(f"Unknown ticket '{key}' in depends_on (existing: "
                             f"{', '.join(x.key for x in tickets(db, case.id)) or 'none'}).")
        dep_ids.append(t.id)
    for t in tickets(db, case.id):
        if _norm(t.title) == _norm(title):
            raise ValueError(f"{t.key} already covers '{title}'.")
    row = Ticket(key=next_ticket_key(db), case_id=case.id, title=title.strip(), description=description.strip(),
                 acceptance_criteria=[a.strip() for a in acceptance_criteria if a.strip()], depends_on=dep_ids,
                 prd_id=prd.id, status="todo")
    db.add(row)
    db.flush()
    if case.stage in ("product", "awaiting_approval"):
        case.stage = "tracking"
        if emit:
            emit("case.updated", actions.case_payload(case))
    actions.post_message(db, case, f"Created **{row.key}**: {row.title}", author_type="system", meta={
        "kind": "ticket", "ticket_id": row.id, "ticket_key": row.key, "title": row.title,
        "acceptance_criteria": row.acceptance_criteria, "depends_on": depends_on, "prd_version": prd.version},
        emit=emit)
    audit.record(db, action="ticket.created", actor_type="agent", case_id=case.id,
                 payload={"ticket": row.key, "title": row.title, "depends_on": depends_on, "prd_id": prd.id})
    emit_product(case, emit, "ticket")
    return row


# --------------------------------------------------------------------------- diff + context
def prd_lines(body: dict[str, Any]) -> dict[str, list[str]]:
    """Each section as plain lines, for diffs and for the model's context."""
    out: dict[str, list[str]] = {}
    for key in SECTION_ORDER:
        val = body.get(key)
        if not val:
            continue
        if key in ("requirements", "proposed"):
            out[key] = [f"[{d['topic']}] {d['statement']} ({d['source']})" for d in val]
        elif key == "conflicts":
            out[key] = [f"[{c['topic']}] agreed: {c['agreed']} vs new: {c['incoming']} ({c['incoming_by']})"
                        for c in val]
        elif key == "alternatives":
            out[key] = [f"{'(recommended) ' if a.get('recommended') else ''}{a.get('option', '')}: "
                        f"{a.get('tradeoffs', '')}".strip() for a in val]
        elif isinstance(val, list):
            out[key] = [str(x) for x in val]
        else:
            out[key] = [line for line in str(val).splitlines() if line.strip()]
    return out


def diff_versions(old: PRD, new: PRD) -> list[dict[str, Any]]:
    a, b = prd_lines(old.body or {}), prd_lines(new.body or {})
    sections = []
    for key in SECTION_ORDER:
        la, lb = a.get(key, []), b.get(key, [])
        if not la and not lb:
            continue
        ops = []
        for line in difflib.ndiff(la, lb):
            tag, text = line[:2], line[2:]
            if tag == "? ":
                continue
            ops.append({"op": {"  ": "same", "- ": "removed", "+ ": "added"}[tag], "text": text})
        changed = any(o["op"] != "same" for o in ops)
        sections.append({"key": key, "title": SECTION_TITLES[key], "changed": changed, "lines": ops})
    return sections


def state_lines(db: Session, case: Case) -> list[str]:
    """Product state for the model's context (empty when the case has none)."""
    ds = decisions(db, case.id)
    all_prds = prds(db, case.id)
    confl = list(db.execute(select(Conflict).where(Conflict.case_id == case.id).order_by(Conflict.id)).scalars())
    tix = tickets(db, case.id)
    appr = list(db.execute(select(Approval).where(Approval.case_id == case.id).order_by(Approval.id)).scalars())
    if not (ds or all_prds or confl or tix) and case.type not in ("feature", "enhancement"):
        return []
    out = ["", "Product state:"]
    if all_prds:
        latest, signed = all_prds[-1], approved_prd(db, case.id)
        line = f"- PRD: latest v{latest.version} [{latest.status}] \"{latest.title}\""
        if signed and signed.id != latest.id:
            line += f"; in force: approved v{signed.version}"
        out.append(line)
        missing = [s for s in ("problem", "affected_users", "impact", "success_metrics", "acceptance_criteria")
                   if not latest.body.get(s)]
        if missing:
            out.append(f"  PRD sections still empty: {', '.join(missing)}")
        if latest.body.get("open_questions"):
            out.append("  Open questions: " + " | ".join(latest.body["open_questions"][:6]))
    else:
        out.append("- PRD: none yet")
    agreed = [d for d in ds if d.status == "agreed"]
    proposed = [d for d in ds if d.status == "proposed"]
    out.append("Agreed decisions (binding; input that contradicts one must go through raise_conflict):")
    out += [f"- D{d.id} {d.topic}: {d.statement} [{_user_label(db, d.source_user_id)}"
            f"{', approved' if d.approved_by else ''}]" for d in agreed] or ["- (none)"]
    out.append("Proposed decisions (not agreed; never present them as requirements):")
    out += [f"- D{d.id} {d.topic}: {d.statement} [{_user_label(db, d.source_user_id)}]" for d in proposed] \
        or ["- (none)"]
    if confl:
        out.append("Conflicts (only a PM or approver resolves them):")
        for c in confl:
            a, b = db.get(Decision, c.decision_a_id), db.get(Decision, c.decision_b_id)
            if c.status == "open":
                out.append(f"- C{c.id} OPEN {c.topic}: agreed D{a.id} \"{a.statement}\" vs new D{b.id} "
                           f"\"{b.statement}\" ({_user_label(db, b.source_user_id)})")
            else:
                w = db.get(Decision, c.winning_decision_id) if c.winning_decision_id else None
                out.append(f"- C{c.id} resolved by {_name(db, c.resolved_by)} ({c.outcome}): "
                           f"\"{w.statement if w else ''}\". Reason: {c.resolution}")
    pend = [a for a in appr if a.status == "pending"]
    done = [a for a in appr if a.status in ("approved", "rejected")][-3:]
    if pend or done:
        out.append("Approvals:")
        out += [f"- A{a.id} {a.title} [pending, {a.requested_from_role}]" for a in pend]
        out += [f"- A{a.id} {a.title} [{a.status} by {_name(db, a.decided_by)}]"
                + (f": {a.reason}" if a.reason else "") for a in done]
    if tix:
        keys = {t.id: t.key for t in tix}
        out.append("Tickets:")
        out += [f"- {t.key} [{t.status}] {t.title}"
                + (f" (depends on {', '.join(keys.get(i, str(i)) for i in t.depends_on)})" if t.depends_on else "")
                for t in tix]
    return out
