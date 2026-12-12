"""Learning from people: feedback -> lessons, closed cases -> resolved-case knowledge, requester memory.

Nothing here calls a model. Lessons are written deterministically from what a person said, with the
person and the case as provenance, so a lesson can always be traced and removed. They are ordinary
``knowledge_items`` (kind ``lesson``), so the same retrieval that ranks rules and docs finds them; the
context builder also shows the top lessons for the case in their own section so the model applies them.

Requester memory: stable facts about a person (systems they use, report preferences, their centre)
are stored in ``users.profile`` with the case and message they came from, shown in every later case of
theirs, and never asked again. People can see and delete what is remembered about them.
"""
from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..models import Case, Classification, Feedback, KnowledgeItem, Message, User, utcnow

LESSON_AUTHORITY = 60  # a person's correction: above chat and wiki notes, below policy and regulation
RESOLVED_AUTHORITY = 45
PROFILE_KEY = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
PROFILE_MAX_KEYS = 25
# Never stored in memory, even if someone says it: identifiers and secrets belong in proper systems.
SENSITIVE_KEYS = re.compile(r"(phone|mobile|email|pan|aadhaar|aadhar|password|otp|account_number|address|dob|"
                            r"salary|health|religion|caste)", re.I)
PROTECTED_KEYS = {"name", "role", "team", "title", "email"}


def _clip(text: str, n: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


# --------------------------------------------------------------------------- feedback -> lessons
def record_feedback(db: Session, user: User, case: Case, *, target_type: str, target_id: int, verdict: str,
                    correction: str = "") -> tuple[Feedback, KnowledgeItem | None]:
    """Store a thumbs up / down / correction. A down vote with text, or a correction, becomes a lesson."""
    if verdict not in ("up", "down", "correction"):
        raise ValueError("verdict must be up, down or correction")
    correction = correction.strip()
    if verdict == "correction" and len(correction) < 5:
        raise ValueError("Write the correction (what the agent should have said or done).")
    said = ""
    if target_type == "message":
        msg = db.get(Message, target_id)
        if not msg or msg.case_id != case.id or msg.author_type != "agent":
            raise ValueError("Feedback goes on the agent's own messages in this case.")
        said = msg.content
    elif target_type == "classification":
        cls = db.get(Classification, target_id)
        if not cls or cls.case_id != case.id:
            raise ValueError("Unknown classification for this case.")
        said = f"classified the case as {cls.label}: {cls.rationale}"
    else:
        raise ValueError("target_type must be message or classification")

    # one vote per person per target: a new vote replaces the old one (kept in the audit log)
    prev = db.execute(select(Feedback).where(Feedback.user_id == user.id, Feedback.target_type == target_type,
                                             Feedback.target_id == target_id)).scalars().all()
    for p in prev:
        db.delete(p)
    fb = Feedback(case_id=case.id, target_type=target_type, target_id=target_id, user_id=user.id,
                  verdict=verdict, correction=correction)
    db.add(fb)
    db.flush()
    lesson = None
    if correction and verdict in ("down", "correction"):
        lesson = add_lesson(db, case, user, said=said, correction=correction, target_type=target_type,
                            feedback_id=fb.id)
    audit.record(db, action="feedback.recorded", actor_type="user", actor_id=user.id, case_id=case.id,
                 payload={"target_type": target_type, "target_id": target_id, "verdict": verdict,
                          "lesson_id": lesson.id if lesson else None})
    return fb, lesson


def add_lesson(db: Session, case: Case, user: User, *, said: str, correction: str, target_type: str,
               feedback_id: int | None = None, title: str = "") -> KnowledgeItem:
    title = title or f"Lesson ({case.type}): {_clip(correction, 90)}"
    body = (f"From case {case.key} ({case.type}): \"{_clip(case.title, 140)}\".\n"
            f"What the agent did: {_clip(said, 400)}\n"
            f"Correction from {user.name} ({user.role}, {user.team}): {correction}\n"
            "Apply this when a similar request comes in. It is a person's correction, not a business rule: "
            "a current rule or policy wins if they disagree.")
    item = KnowledgeItem(kind="lesson", title=title[:240], body=body, authority=LESSON_AUTHORITY,
                         tags=[t for t in {case.type, target_type, "feedback", user.team.lower()} if t],
                         source=f"feedback:{feedback_id}" if feedback_id else f"case:{case.key}",
                         case_id=case.id, effective_from=utcnow())
    db.add(item)
    db.flush()
    audit.record(db, action="lesson.created", actor_type="user", actor_id=user.id, case_id=case.id,
                 payload={"knowledge_id": item.id, "title": item.title})
    return item


def lesson_from_override(db: Session, case: Case, user: User, *, old: str, new: str, reason: str,
                         feedback_id: int | None = None) -> KnowledgeItem:
    return add_lesson(db, case, user, said=f"classified the case as {old}", target_type="classification",
                      correction=f"It is {new}, not {old}: {reason}", feedback_id=feedback_id,
                      title=f"Lesson (classification): requests like \"{_clip(case.title, 60)}\" are {new}, "
                            f"not {old}")


def lesson_gist(item: KnowledgeItem) -> str:
    """The correction line of a lesson, which is what the model should apply."""
    line = next((ln for ln in item.body.splitlines() if ln.startswith("Correction from")), item.title)
    return _clip(line, 320)


def lessons_for(db: Session, query: str, limit: int = 3) -> list[Any]:
    from ..knowledge import search as ksearch

    return [h for h in ksearch.search(db, query, kinds=["lesson"], limit=limit) if not h.outdated]


# --------------------------------------------------------------------------- resolved cases -> knowledge
def record_resolution(db: Session, case: Case, *, summary: str, outcome: str) -> KnowledgeItem | None:
    """A confirmed resolution becomes searchable precedent for similar future cases."""
    if outcome != "confirmed":
        return None
    facts = [f"{k}: {v}" for k, v in _facts(db, case).items()][:12]
    body = (f"{case.key} ({case.type}), raised by {case.requester.name} ({case.requester.team}).\n"
            f"Request: {case.title}\nResolution: {summary or case.summary}\n"
            + ("Key facts:\n- " + "\n- ".join(facts) if facts else ""))
    item = KnowledgeItem(kind="resolved_case", title=f"{case.key}: {_clip(case.title, 160)}", body=body,
                         authority=RESOLVED_AUTHORITY, tags=[case.type, "resolved"], source=f"case:{case.key}",
                         case_id=case.id, effective_from=utcnow())
    db.add(item)
    db.flush()
    return item


def _facts(db: Session, case: Case) -> dict[str, str]:
    from .context import active_facts

    return {f.key: _clip(f.value, 160) for f in active_facts(db, case.id)}


# --------------------------------------------------------------------------- requester memory
def remember(db: Session, case: Case, *, key: str, value: str, source_message_id: int | None,
             by: str = "agent") -> dict[str, Any]:
    key = key.strip().lower()
    if not PROFILE_KEY.match(key):
        raise ValueError("Use a short snake_case key, e.g. systems_used, report_preference, centre.")
    if key in PROTECTED_KEYS:
        raise ValueError(f"'{key}' comes from the user directory and cannot be changed from a conversation.")
    if SENSITIVE_KEYS.search(key) or SENSITIVE_KEYS.search(value or ""):
        raise ValueError("Personal identifiers and sensitive details are never stored in requester memory.")
    person = case.requester
    if source_message_id is not None:
        msg = db.get(Message, source_message_id)
        if not msg or msg.case_id != case.id or msg.author_id != person.id:
            raise ValueError("Cite a message the requester wrote in this case (source_message_id).")
    profile = dict(person.profile or {})
    if key not in profile and len(profile) >= PROFILE_MAX_KEYS:
        raise ValueError("Requester memory is full; replace an existing key instead.")
    old = profile.get(key)
    entry = {"value": value.strip()[:300], "case": case.key, "message_id": source_message_id,
             "updated_at": utcnow().isoformat(timespec="seconds"), "by": by}
    profile[key] = entry
    person.profile = profile  # reassign so the JSON column is flagged dirty
    audit.record(db, action="profile.remembered", actor_type="agent" if by == "agent" else "user",
                 case_id=case.id, payload={"user_id": person.id, "key": key, "replaced": bool(old)})
    return {"key": key, "value": entry["value"], "replaced": _value(old) if old else None}


def forget(db: Session, user: User, key: str) -> bool:
    profile = dict(user.profile or {})
    if key not in profile:
        return False
    profile.pop(key)
    user.profile = profile
    audit.record(db, action="profile.forgotten", actor_type="user", actor_id=user.id, payload={"key": key})
    return True


def _value(entry: Any) -> str:
    return str(entry.get("value", "")) if isinstance(entry, dict) else str(entry)


def profile_lines(user: User) -> list[str]:
    out = []
    for k, v in (user.profile or {}).items():
        src = f" (learned on {v.get('case')})" if isinstance(v, dict) and v.get("case") else ""
        out.append(f"- {k}: {_clip(_value(v), 200)}{src}")
    return out


def profile_values(user: User) -> dict[str, str]:
    return {k: _value(v) for k, v in (user.profile or {}).items()}
