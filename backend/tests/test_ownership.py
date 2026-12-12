"""Phase 5: ownership (follow-ups, tickets, PR webhook, validation) and learning (feedback, lessons, memory)."""
import hashlib
import hmac
import json
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.agent import context, followups, learning, lifecycle
from app.agent.dispatch import run_sync
from app.core import faults
from app.db import SessionLocal
from app.llm.fake import FakeProvider
from app.llm.router import LLMRouter, set_router
from app.models import (
    Approval,
    Case,
    CaseFact,
    Feedback,
    FixAttempt,
    Followup,
    KnowledgeItem,
    Message,
    Notification,
    Ticket,
    User,
    utcnow,
)

from .conftest import login
from .test_orchestrator import get_case, new_case, rows


def user(db, email):
    return db.execute(select(User).where(User.email == email)).scalar_one()


def set_stage(cid, stage, type_="bug"):
    db = SessionLocal()
    try:
        c = db.get(Case, cid)
        c.stage, c.type = stage, type_
        db.commit()
    finally:
        db.close()


def tick(cid, force=True, now=None):
    db = SessionLocal()
    try:
        return followups.process(db, force=force, case_id=cid, now=now)
    finally:
        db.close()


def fus(cid, kind=None):
    return [f for f in rows(Followup, cid) if kind is None or f.kind == kind]


def notes(cid, kind="followup"):
    return [m for m in rows(Message, cid) if (m.meta or {}).get("kind") == kind]


@pytest.fixture
def no_dispatch(monkeypatch):
    calls = []
    monkeypatch.setattr("app.api.ownership.dispatch", lambda cid, trigger, **kw: calls.append((cid, trigger)))
    return calls


# --------------------------------------------------------------------------- follow-ups
def test_pending_approval_is_chased_with_backoff_then_handed_to_the_pm(client):
    cid = new_case("Please approve the leaderboard export PRD.")
    db = SessionLocal()
    try:
        db.add(Approval(case_id=cid, kind="prd", title="Approve PRD v1: leaderboard export",
                        requested_from_role="approver"))
        db.get(Case, cid).stage = "awaiting_approval"
        db.commit()
    finally:
        db.close()

    t0 = utcnow()
    stats = tick(cid, force=False, now=t0)
    [f] = fus(cid, "chase_approval")
    assert stats["created"] >= 1 and f.attempts == 0 and f.target_role == "approver"
    assert followups._aware(f.due_at) - t0 == timedelta(minutes=240)  # from policy.yaml

    tick(cid, now=t0)  # forced: first reminder
    f = fus(cid, "chase_approval")[0]
    assert f.attempts == 1
    assert followups._aware(f.due_at) - t0 == timedelta(minutes=480)  # 240 * 2^1: exponential backoff
    meera_notes = [n for n in rows(Notification, cid) if n.kind == "followup"]
    assert meera_notes and "waiting for your decision" in meera_notes[0].title
    assert "Reminded Meera Nair" in notes(cid)[-1].content and "reminder 1 of 3" in notes(cid)[-1].content

    tick(cid), tick(cid), tick(cid)  # reminders 2 and 3, then lapse
    f = fus(cid, "chase_approval")[0]
    assert f.status == "lapsed" and f.attempts == 3 and f.result == "handed to pm"
    assert any(n.kind == "escalation" and "no response after 3 reminders" in n.title for n in rows(Notification, cid))
    assert "flagged it to the PM" in notes(cid)[-1].content


def test_followup_settles_when_the_condition_is_met(client):
    cid = new_case("Approval needed for the config change.")
    db = SessionLocal()
    try:
        a = Approval(case_id=cid, kind="tool_call", title="Agent wants to run x", requested_from_role="engineer")
        db.add(a)
        db.get(Case, cid).stage = "awaiting_approval"
        db.commit()
        aid = a.id
    finally:
        db.close()
    tick(cid, force=False)
    db = SessionLocal()
    try:
        db.get(Approval, aid).status = "approved"
        db.commit()
    finally:
        db.close()
    stats = tick(cid)
    assert stats["settled"] == 1 and stats["acted"] == 0
    f = fus(cid, "chase_approval")[0]
    assert f.status == "done" and f.result == "approval approved" and f.attempts == 0


def test_unanswered_question_is_nudged_and_settled_by_a_reply(client):
    cid = new_case("The dashboard is wrong.")
    db = SessionLocal()
    try:
        db.add(Message(case_id=cid, author_type="agent", content="Which number?",
                       meta={"kind": "question", "questions": [{"text": "Which number looks wrong?",
                                                                "fact_key": "expected_value"}]}))
        db.commit()
    finally:
        db.close()
    tick(cid)
    [f] = fus(cid, "ask_info")
    assert f.attempts == 1 and "Which number looks wrong?" in f.message
    nudge = rows(Message, cid)[-1]
    assert nudge.author_type == "agent" and nudge.meta["kind"] == "followup" and "still need" in nudge.content
    db = SessionLocal()
    try:
        c = db.get(Case, cid)
        db.add(Message(case_id=cid, author_type="user", author_id=c.requester_id, content="Total collected."))
        db.commit()
    finally:
        db.close()
    tick(cid)
    assert fus(cid, "ask_info")[0].status == "done"


def test_a_failing_delivery_is_retried_with_backoff(client):
    cid = new_case("Validate please.")
    set_stage(cid, "validating")
    db = SessionLocal()
    try:
        faults.set_flag(db, "followup_error", True)
        db.commit()
    finally:
        db.close()
    try:
        stats = tick(cid)
        assert stats["errors"] == 1
        f = fus(cid, "validate_fix")[0]
        assert f.status == "pending" and f.attempts == 1 and f.result.startswith("error: RuntimeError")
        assert notes(cid) == []  # nothing half-sent
    finally:
        db = SessionLocal()
        faults.set_flag(db, "followup_error", False)
        db.commit()
        db.close()
    stats = tick(cid)
    assert stats["acted"] == 1 and fus(cid, "validate_fix")[0].attempts == 2


def test_validation_lapse_closes_the_case_as_no_response(client):
    cid = new_case("Validate please, again.")
    set_stage(cid, "validating")
    for _ in range(3):
        tick(cid)
    assert get_case(cid).stage == "closed"
    closed = notes(cid, "case_closed")[-1]
    assert closed.meta["outcome"] == "no_response" and "Reopen it any time" in closed.content


# --------------------------------------------------------------------------- tickets
def _tickets(cid, n=2, chain=True):
    db = SessionLocal()
    try:
        out = []
        for i in range(n):
            t = Ticket(key=f"ENG-{900 + cid * 10 + i}", case_id=cid, title=f"Ticket {i}", status="todo",
                       depends_on=[out[-1].id] if (chain and out) else [])
            db.add(t)
            db.flush()
            out.append(t)
        db.get(Case, cid).stage = "tracking"
        db.commit()
        return [(t.id, t.key) for t in out]
    finally:
        db.close()


def test_ticket_rules_and_all_done_moves_the_case_to_validating(client):
    cid = new_case("Build the export.")
    set_stage(cid, "tracking", "feature")
    (a_id, a_key), (b_id, b_key) = _tickets(cid)
    vikram, priya = login(client, "vikram@credresolve.dev"), login(client, "priya@credresolve.dev")

    assert client.patch(f"/api/tickets/{b_id}", json={"status": "done"}, headers=priya).status_code == 403
    r = client.patch(f"/api/tickets/{b_id}", json={"status": "done"}, headers=vikram)
    assert r.status_code == 409 and a_key in r.json()["detail"]  # dependency not done
    assert client.patch(f"/api/tickets/{a_id}", json={"status": "blocked"}, headers=vikram).status_code == 409
    r = client.patch(f"/api/tickets/{a_id}", json={"status": "blocked", "blocked_reason": "Waiting for Finance API"},
                     headers=vikram)
    assert r.status_code == 200 and r.json()["blocked_reason"] == "Waiting for Finance API"
    assert any(n.kind == "ticket" and "blocked" in n.title for n in rows(Notification, cid))

    listed = client.get(f"/api/tickets?case_id={cid}", headers=vikram).json()
    b = next(t for t in listed if t["key"] == b_key)
    assert b["waiting_on"] == [{"key": a_key, "status": "blocked"}] and b["case_stage"] == "tracking"

    tick(cid)  # the ticket check flags the blocker to the PM
    assert "Blocked" in notes(cid)[-1].content and a_key in notes(cid)[-1].content

    assert client.patch(f"/api/tickets/{a_id}", json={"status": "done"}, headers=vikram).json()["blocked_reason"] == ""
    assert get_case(cid).stage == "tracking"
    client.patch(f"/api/tickets/{b_id}", json={"status": "done"}, headers=vikram)
    assert get_case(cid).stage == "validating"
    ask = notes(cid, "validation_request")[-1]
    assert "All 2 tickets" in ask.content and "Build the export." in ask.content
    tick(cid, force=False)
    assert fus(cid, "check_ticket")[0].status == "done"
    assert fus(cid, "validate_fix")[0].status == "pending"


# --------------------------------------------------------------------------- PR webhook
def _sign(body: bytes) -> str:
    return "sha256=" + hmac.new(b"test-webhook-secret", body, hashlib.sha256).hexdigest()


def test_github_webhook_merged_pr_moves_the_case_to_validating(client):
    cid = new_case("Dashboard total is wrong.")
    set_stage(cid, "tracking")
    db = SessionLocal()
    try:
        db.add(FixAttempt(case_id=cid, attempt_no=1, branch=f"credresolve/cr-{cid}-fix-1", status="pr_open",
                          pr_url="https://github.com/x/y/pull/9"))
        db.commit()
    finally:
        db.close()
    payload = {"action": "closed", "pull_request": {
        "merged": True, "html_url": "https://github.com/x/y/pull/9", "title": "Fix dashboard IST window",
        "head": {"ref": f"credresolve/cr-{cid}-fix-1"}, "merged_by": {"login": "vikram-rao"}}}
    body = json.dumps(payload).encode()
    h = {"X-GitHub-Event": "pull_request", "Content-Type": "application/json"}
    assert client.post("/api/webhooks/github", content=body, headers={**h, "X-Hub-Signature-256": "sha256=bad"}
                       ).status_code == 401
    r = client.post("/api/webhooks/github", content=body, headers={**h, "X-Hub-Signature-256": _sign(body)})
    assert r.status_code == 200 and r.json()["fix_attempt"]
    assert rows(FixAttempt, cid)[0].status == "merged"
    assert get_case(cid).stage == "validating"
    assert "vikram-rao merged" in notes(cid, "validation_request")[-1].content
    ping = b"{}"
    assert client.post("/api/webhooks/github", content=ping, headers={"X-GitHub-Event": "ping",
                                                                      "X-Hub-Signature-256": _sign(ping)}).json()["pong"]


def test_engineer_can_mark_a_local_patch_merged(client):
    cid = new_case("Calling list wrong.")
    set_stage(cid, "tracking")
    db = SessionLocal()
    try:
        f = FixAttempt(case_id=cid, attempt_no=1, branch=f"credresolve/local-{cid}", status="pr_local")
        db.add(f)
        db.commit()
        fid = f.id
    finally:
        db.close()
    assert client.post(f"/api/fix-attempts/{fid}/mark", json={"action": "merged"},
                       headers=login(client, "priya@credresolve.dev")).status_code == 403
    r = client.post(f"/api/fix-attempts/{fid}/mark", json={"action": "merged"},
                    headers=login(client, "vikram@credresolve.dev"))
    assert r.status_code == 200 and get_case(cid).stage == "validating"


def test_webhook_moves_referenced_tickets(client):
    cid = new_case("Export feature.")
    (a_id, a_key), = _tickets(cid, n=1)
    payload = {"action": "opened", "pull_request": {"merged": False, "html_url": "u", "title": f"{a_key}: export",
                                                    "head": {"ref": "feature/export"}, "user": {"login": "dev"}}}
    body = json.dumps(payload).encode()
    r = client.post("/api/webhooks/github", content=body, headers={"X-GitHub-Event": "pull_request",
                                                                    "X-Hub-Signature-256": _sign(body)})
    assert r.json()["tickets"] == [{"key": a_key, "status": "in_review"}]


# --------------------------------------------------------------------------- validation
def test_requester_validation_closes_or_reopens(client, no_dispatch):
    cid = new_case("Collection dashboard total is off by 30k.")
    set_stage(cid, "validating")
    vikram, priya = login(client, "vikram@credresolve.dev"), login(client, "priya@credresolve.dev")
    assert client.post(f"/api/cases/{cid}/validate", json={"solved": True}, headers=vikram).status_code == 403

    r = client.post(f"/api/cases/{cid}/validate", json={"solved": False, "comment": "Still 12k off for Jaipur."},
                    headers=priya)
    assert r.status_code == 200 and r.json()["stage"] == "investigating"
    c = get_case(cid)
    assert c.reopen_count == 1 and no_dispatch == [(cid, "reopened")]
    fact = [f for f in rows(CaseFact, cid) if f.key == "not_solved_reason"][-1]
    assert fact.value == "Still 12k off for Jaipur." and fact.source_type == "human"
    db = SessionLocal()
    try:
        assert "REOPENED 1x" in context.state_block(db, db.get(Case, cid))
    finally:
        db.close()

    assert client.post(f"/api/cases/{cid}/validate", json={"solved": True}, headers=priya).status_code == 409
    set_stage(cid, "validating")
    r = client.post(f"/api/cases/{cid}/validate", json={"solved": True, "comment": "Matches the ledger now."},
                    headers=priya)
    assert r.json()["stage"] == "closed" and get_case(cid).closed_at is not None
    item = next(k for k in rows(KnowledgeItem, cid) if k.kind == "resolved_case")
    assert "Matches the ledger now." in item.body
    assert [f.verdict for f in rows(Feedback, cid) if f.target_type == "case"] == ["down", "up"]


def test_agent_closes_only_on_the_requesters_word(client):
    cid = new_case("Is the fix live?")
    set_stage(cid, "validating")
    db = SessionLocal()
    try:
        c = db.get(Case, cid)
        mine = Message(case_id=cid, author_type="user", author_id=c.requester_id, content="Yes, numbers match now.")
        other = Message(case_id=cid, author_type="user", author_id=user(db, "vikram@credresolve.dev").id,
                        content="Looks fixed to me.")
        db.add_all([mine, other])
        db.commit()
        mine_id, other_id = mine.id, other.id
    finally:
        db.close()
    close = lambda mid: {"name": "close_case", "args": {"source_message_id": mid,  # noqa: E731
                                                        "summary": "Dashboard now uses the IST day window."}}
    set_router(LLMRouter(FakeProvider([{"tool_calls": [close(other_id)]}, {"tool_calls": [close(mine_id)]}])))
    try:
        run_sync(cid, "message")
    finally:
        set_router(None)
    assert get_case(cid).stage == "closed"
    steps = [s for s in rows(__import__("app.models", fromlist=["AgentStep"]).AgentStep, cid) if s.kind == "tool"]
    assert steps[0].result_status == "error" and "Only the requester" in steps[0].result_preview


def test_closed_case_reopens_when_the_requester_says_it_is_back(client):
    cid = new_case("Call list skipped again.")
    set_stage(cid, "closed", "config")
    db = SessionLocal()
    try:
        c = db.get(Case, cid)
        m = Message(case_id=cid, author_type="user", author_id=c.requester_id, content="It is happening again today.")
        db.add(m)
        db.commit()
        mid = m.id
    finally:
        db.close()
    script = [{"tool_calls": [{"name": "reopen_case", "args": {"reason": "Happening again today",
                                                               "source_message_id": mid}}]},
              {"text": "Reopened. I'll re-check the calling-hours config first."}]
    set_router(LLMRouter(FakeProvider(script)))
    try:
        run_sync(cid, "message")
    finally:
        set_router(None)
    assert get_case(cid).stage == "investigating" and get_case(cid).reopen_count == 1


# --------------------------------------------------------------------------- learning
def test_thumbs_down_with_correction_becomes_a_lesson_used_in_later_cases(client):
    cid = new_case("Agents in Jaipur say the leaderboard is slow.")
    db = SessionLocal()
    try:
        m = Message(case_id=cid, author_type="agent", content="Which leaderboard is slow, and since when?")
        db.add(m)
        db.commit()
        mid = m.id
    finally:
        db.close()
    ananya = login(client, "ananya@credresolve.dev")
    r = client.post(f"/api/cases/{cid}/feedback", json={"target_type": "message", "target_id": mid, "verdict": "up"},
                    headers=ananya)
    assert r.status_code == 201
    r = client.post(f"/api/cases/{cid}/feedback", json={
        "target_type": "message", "target_id": mid, "verdict": "down",
        "correction": "For leaderboard slowness, first check the nightly leaderboard refresh job before asking."},
        headers=ananya)
    assert r.status_code == 201
    mine = client.get(f"/api/cases/{cid}/feedback", headers=ananya).json()
    assert [f["verdict"] for f in mine] == ["down"]  # a new vote replaces the old one
    lesson = next(k for k in rows(KnowledgeItem, cid) if k.kind == "lesson")
    assert lesson.authority == learning.LESSON_AUTHORITY and "Ananya Iyer" in lesson.body

    later = new_case("The leaderboard is slow for the Pune team.", email="rahul@credresolve.dev")
    db = SessionLocal()
    try:
        block = context.state_block(db, db.get(Case, later))
    finally:
        db.close()
    assert "Lessons from past human feedback" in block and "nightly leaderboard refresh job" in block

    bad = client.post(f"/api/cases/{cid}/feedback", json={"target_type": "message", "target_id": 999999,
                                                          "verdict": "up"}, headers=ananya)
    assert bad.status_code == 422


def test_classification_override_writes_a_lesson(client, monkeypatch):
    monkeypatch.setattr("app.api.cases.dispatch", lambda *a, **k: None)
    cid = new_case("Calls to borrowers stop at 7 pm, please fix.")
    db = SessionLocal()
    try:
        from app.agent import actions

        actions.classify(db, db.get(Case, cid), label="bug", confidence=0.7, rationale="looks broken",
                         trigger="initial", decided_by="agent")
        db.commit()
    finally:
        db.close()
    r = client.post(f"/api/cases/{cid}/classification/override",
                    json={"label": "config", "reason": "RBI calling-hours rule, not a defect."},
                    headers=login(client, "vikram@credresolve.dev"))
    assert r.status_code == 201
    lesson = next(k for k in rows(KnowledgeItem, cid) if k.kind == "lesson")
    assert "are config, not bug" in lesson.title


def test_requester_memory_is_saved_reused_and_forgettable(client):
    cid = new_case("Finance export question.", email="rahul@credresolve.dev")
    db = SessionLocal()
    try:
        c = db.get(Case, cid)
        m = Message(case_id=cid, author_type="user", author_id=c.requester_id,
                    content="We reconcile everything in Tally, and I prefer Excel files.")
        db.add(m)
        db.commit()
        mid = m.id
    finally:
        db.close()
    remember = {"name": "remember_about_requester", "args": {"key": "systems_used", "value": "Tally (reconciliation)",
                                                              "source_message_id": mid}}
    sensitive = {"name": "remember_about_requester", "args": {"key": "phone_number", "value": "98xxxx",
                                                               "source_message_id": mid}}
    ask = {"name": "ask_user", "args": {"questions": [{"text": "Which system do you reconcile in?",
                                                       "fact_key": "systems_used"}]}}
    set_router(LLMRouter(FakeProvider([{"tool_calls": [remember, sensitive]}, {"tool_calls": [ask]},
                                       {"text": "Noted."}])))
    try:
        run_sync(cid, "message")
    finally:
        set_router(None)
    from app.models import AgentStep

    st = {(s.tool_name, s.result_status) for s in rows(AgentStep, cid) if s.kind == "tool"}
    assert ("remember_about_requester", "ok") in st and ("remember_about_requester", "error") in st
    assert ("ask_user", "error") in st  # already remembered: not asked
    rahul = login(client, "rahul@credresolve.dev")
    mem = client.get("/api/me/memory", headers=rahul).json()
    assert mem[0]["key"] == "systems_used" and mem[0]["case"] == get_case(cid).key

    later = new_case("Another export question.", email="rahul@credresolve.dev")
    db = SessionLocal()
    try:
        assert "systems_used: Tally (reconciliation) (learned on" in context.state_block(db, db.get(Case, later))
    finally:
        db.close()
    detail = client.get(f"/api/cases/{later}", headers=rahul).json()
    assert detail["requester_memory"][0]["key"] == "systems_used"
    assert client.delete("/api/me/memory/systems_used", headers=rahul).status_code == 200
    assert client.get("/api/me/memory", headers=rahul).json() == []


# --------------------------------------------------------------------------- insights + notifications
def test_insights_and_notifications(client):
    ananya = login(client, "ananya@credresolve.dev")
    assert client.get("/api/insights", headers=login(client, "priya@credresolve.dev")).status_code == 403
    data = client.get("/api/insights", headers=ananya).json()
    assert data["totals"]["cases"] >= 1 and len(data["series"]) == 14
    assert data["rates"]["resolution"]["den"] == data["totals"]["cases"]
    assert data["learning"]["lessons"] >= 1 and data["followups"]["sent"] >= 1
    assert {"key", "cost_usd", "llm_calls", "hours_open"} <= set(data["cases"][0])

    meera = login(client, "meera@credresolve.dev")
    assert client.get("/api/notifications/summary", headers=meera).json()["unread"] >= 1
    assert client.post("/api/notifications/read-all", headers=meera).json()["ok"]
    assert client.get("/api/notifications/summary", headers=meera).json()["unread"] == 0

    admin = login(client, "admin@credresolve.dev")
    assert client.post("/api/followups/run", headers=ananya).status_code == 403
    assert client.post("/api/followups/run", headers=admin).json()["ok"]
    assert isinstance(client.get("/api/followups?state=all", headers=ananya).json(), list)


def test_lifecycle_guards():
    db = SessionLocal()
    try:
        c = db.execute(select(Case)).scalars().first()
        with pytest.raises(ValueError):
            lifecycle.reopen_case(db, c, reason="x")
        with pytest.raises(ValueError):
            learning.remember(db, c, key="email", value="a@b.c", source_message_id=None)
    finally:
        db.rollback()
        db.close()


def test_ticket_check_nudges_engineering_only_about_stale_tickets(client):
    cid = new_case("Build the leaderboard.")
    (a_id, a_key), (b_id, b_key) = _tickets(cid, chain=False)
    tick(cid)  # fresh tickets: nothing stale, nothing blocked -> no note in the case
    assert notes(cid) == []
    later = utcnow() + timedelta(days=3)
    tick(cid, now=later)  # three days without movement
    assert f"No movement on {a_key}, {b_key}" in notes(cid)[-1].content
    assert any(n.kind == "followup" and "no movement" in n.title for n in rows(Notification, cid))
