"""Phase 4: product requirement management (Scenarios 2 and 4) and the rules behind it."""
import pytest
from sqlalchemy import select

from app.agent import product
from app.agent.dispatch import run_sync
from app.agent.policy import PolicyEngine
from app.agent.tools import registry
from app.db import SessionLocal
from app.demo import product_flows as flows
from app.llm.fake import FakeProvider
from app.llm.router import LLMRouter, set_router
from app.models import (
    PRD,
    AgentStep,
    Approval,
    Case,
    Classification,
    Conflict,
    Decision,
    Message,
    Notification,
    Ticket,
    User,
)

from .conftest import login
from .test_orchestrator import get_case, new_case, rows


def problems(case_id: int) -> list[tuple[str, str]]:
    return [(s.tool_name, s.result_preview) for s in rows(AgentStep, case_id)
            if s.result_status in ("denied", "error", "escalated")]


def user(db, email: str) -> User:
    return db.execute(select(User).where(User.email == email)).scalar_one()


def open_case(text: str, email: str) -> int:
    return new_case(text, email=email)


# --------------------------------------------------------------------------- Scenario 2
def test_scenario_2_vague_ai_request_becomes_an_approved_prd_and_tickets(client):
    c = flows.run_scenario_2(open_case)
    assert problems(c) == []
    msgs = rows(Message, c)
    first_agent = next(m for m in msgs if m.author_type == "agent")
    # It asked about the problem and the metric before anything else, after reading the time study
    assert first_agent.meta["kind"] == "question"
    assert {q["fact_key"] for q in first_agent.meta["questions"]} == {"underlying_problem", "success_metric"}
    assert "14 minutes" in first_agent.content
    assert [x.label for x in rows(Classification, c)] == ["feature"]

    by_topic = {}
    for d in rows(Decision, c):
        by_topic.setdefault(d.topic, []).append(d.status)
    # the agent's own options were proposals, replaced once Priya chose
    assert by_topic["solution.no_ai"] == ["superseded", "agreed"]
    assert by_topic["solution.ai_assist"] == ["superseded", "agreed"]
    assert by_topic["success.metric"] == ["agreed"]
    assert by_topic["ai.languages"] == ["proposed"]  # nobody asked for it: never a requirement

    v1, v2 = rows(PRD, c)
    assert v1.status == "superseded" and v1.body["requirements"] == [] and len(v1.body["alternatives"]) == 3
    assert v2.status == "approved"
    reqs = {r["topic"] for r in v2.body["requirements"]}
    assert reqs == {"solution.no_ai", "solution.ai_assist", "success.metric"}
    assert [p["topic"] for p in v2.body["proposed"]] == ["ai.languages"]
    assert v2.body["problem"] == v1.body["problem"]  # carried over, not lost

    t = rows(Ticket, c)
    assert len(t) == 3 and all(x.acceptance_criteria and x.prd_id == v2.id for x in t)
    assert t[1].depends_on == [t[0].id] and t[2].depends_on == [t[0].id]
    assert get_case(c).stage == "tracking"
    [appr] = rows(Approval, c)
    assert appr.status == "approved" and appr.kind == "prd"


# --------------------------------------------------------------------------- Scenario 4
def test_scenario_4_conflict_never_overwrites_agreed_decisions(client):
    db = SessionLocal()
    c = db.execute(select(Case).where(Case.key == "CR-1004")).scalar_one().id
    db.close()
    agreed_before = {d.topic: d.statement for d in rows(Decision, c) if d.status == "agreed"}

    flows.say(c, "priya@credresolve.dev", flows.SCENARIO_4_MESSAGE)
    flows.play(c, flows.scenario_4_run_1(c))
    assert problems(c) == []
    conflicts = rows(Conflict, c)
    assert [x.topic for x in conflicts] == ["export.frequency", "export.format"]
    assert all(x.status == "open" and x.suggestion for x in conflicts)
    # agreed decisions untouched, the approved PRD still in force
    assert {d.topic: d.statement for d in rows(Decision, c) if d.status == "agreed"} == agreed_before
    v1, v2 = rows(PRD, c)
    assert v1.status == "approved" and v2.status == "draft"
    assert v2.body["requirements_changed_since_approval"] is False and len(v2.body["conflicts"]) == 2
    assert [m.meta.get("kind") for m in rows(Message, c)].count("conflict") == 2
    db = SessionLocal()
    try:
        notified = {n.user_id for n in db.execute(select(Notification).where(Notification.case_id == c,
                                                                             Notification.kind == "conflict"))
                    .scalars()}
        assert {user(db, e).id for e in ("ananya@credresolve.dev", "meera@credresolve.dev",
                                         "rahul@credresolve.dev")} <= notified
        # nobody can approve or ticket around an open conflict
        case = db.get(Case, c)
        assert any("conflict" in b for b in product.approval_blockers(db, case, product.latest_prd(db, c)))
        with pytest.raises(ValueError, match="Conflicts are still open"):
            product.create_ticket(db, case, title="Hourly Excel export", description="x" * 30,
                                  acceptance_criteria=["a"], depends_on=[])
    finally:
        db.rollback()
        db.close()

    flows.say(c, "priya@credresolve.dev", flows.SCENARIO_4_REPLY)
    flows.play(c, flows.scenario_4_run_2(c))
    flows.resolve(c, "export.frequency", "ananya@credresolve.dev", "combine", statement=flows.SCENARIO_4_COMBINED,
                  rationale="Finance needs final numbers; Ops needs a live view.")
    flows.resolve(c, "export.format", "ananya@credresolve.dev", "keep_existing", rationale="Ledger import needs CSV.")
    statuses = {(d.topic, d.statement[:20]): d.status for d in rows(Decision, c)}
    assert sorted(statuses.values()).count("rejected") == 2  # Priya's two inputs, kept as history
    freq = [d for d in rows(Decision, c) if d.topic == "export.frequency"]
    assert [d.status for d in freq] == ["superseded", "rejected", "agreed"] and freq[-1].supersedes_id == freq[0].id

    flows.play(c, flows.scenario_4_run_3(c), trigger="conflict_resolved")
    assert get_case(c).stage == "awaiting_approval"
    flows.approve_pending(c, "meera@credresolve.dev", "Good compromise.")
    assert get_case(c).stage == "tracking"  # back where it was before the approval request
    flows.play(c, flows.scenario_4_run_4(c), trigger="approval")
    assert problems(c) == []
    prds = rows(PRD, c)
    assert [p.status for p in prds] == ["approved", "superseded", "approved"]
    assert prds[-1].body["requirements_changed_since_approval"] is True
    assert prds[1].body["open_questions"] and prds[-1].body["open_questions"] == []  # explicitly cleared
    assert prds[-1].body["success_metrics"] == prds[0].body["success_metrics"]  # omitted, carried over
    assert rows(Ticket, c)[-1].title.startswith("Intraday collections view")

    diff = product.diff_versions(prds[0], prds[-1])
    req = next(s for s in diff if s["key"] == "requirements")
    assert req["changed"] and any(o["op"] == "added" and "intraday" in o["text"] for o in req["lines"])
    assert any(o["op"] == "removed" and "07:00 IST, covering" in o["text"] for o in req["lines"])


# --------------------------------------------------------------------------- rules
@pytest.fixture
def pcase(client):
    """A fresh feature case with one agreed decision (from the requester) and a message from a stakeholder."""
    cid = new_case("We need a weekly agent leaderboard export.", email="rahul@credresolve.dev")
    db = SessionLocal()
    try:
        case = db.get(Case, cid)
        case.type, case.stage = "feature", "product"
        rahul_msg = db.execute(select(Message).where(Message.case_id == cid)).scalars().first()
        priya = user(db, "priya@credresolve.dev")
        other = Message(case_id=cid, author_type="user", author_id=priya.id, content="Make it daily instead.")
        db.add(other)
        db.flush()
        product.add_decision(db, case, topic="export.frequency", statement="Weekly, on Monday 08:00 IST.",
                             status="agreed", source_message_id=rahul_msg.id)
        db.commit()
        yield {"id": cid, "rahul_msg": rahul_msg.id, "priya_msg": other.id}
    finally:
        db.close()


def tool(cid: int, name: str, **args):
    db = SessionLocal()
    try:
        case = db.get(Case, cid)
        ctx = registry.ToolContext(db=db, case=case, actor=case.requester)
        out = registry.execute(ctx, name, args)
        db.commit()
        return out
    finally:
        db.close()


def test_only_people_with_standing_can_agree(pcase):
    c = pcase["id"]
    r = tool(c, "propose_decision", topic="export.columns", statement="Agent, calls, PTPs.", status="agreed")
    assert not r.ok and "Only a person can agree" in r.error
    r = tool(c, "propose_decision", topic="export.columns", statement="Agent, calls, PTPs.", status="agreed",
             source_message_id=pcase["priya_msg"])
    assert not r.ok and "cannot agree decisions" in r.error  # a stakeholder, not the requester / PM / approver
    r = tool(c, "propose_decision", topic="export.columns", statement="Agent, calls, PTPs.",
             source_message_id=pcase["priya_msg"])
    assert r.ok and r.data["status"] == "proposed"


def test_contradicting_an_agreed_decision_is_refused_and_routed_to_a_conflict(pcase):
    c = pcase["id"]
    r = tool(c, "propose_decision", topic="export.frequency", statement="Daily at 07:00.", status="proposed")
    assert not r.ok and "raise_conflict" in r.error
    r = tool(c, "raise_conflict", topic="export.cadence", new_statement="Daily.", source_message_id=pcase["priya_msg"],
             summary="Priya wants a daily export, which differs from the weekly one.")
    assert not r.ok and "no agreed decision" in r.error
    r = tool(c, "raise_conflict", topic="export.frequency", new_statement="Daily at 07:00 IST.",
             source_message_id=pcase["priya_msg"], summary="Priya (Ops) wants it daily; Rahul agreed weekly.",
             suggestion="Weekly file plus a daily dashboard tile.")
    assert r.ok
    again = tool(c, "raise_conflict", topic="export.frequency", new_statement="Daily at 07:00 IST.",
                 source_message_id=pcase["priya_msg"], summary="Priya (Ops) wants it daily; Rahul agreed weekly.")
    assert not again.ok and "already records" in again.error
    assert [d.status for d in rows(Decision, c)] == ["agreed", "proposed"]


def test_prd_approval_and_ticket_preconditions(pcase):
    c = pcase["id"]
    r = tool(c, "create_ticket", title="Build the export", description="Build the weekly export job now.",
             acceptance_criteria=["works"])
    assert not r.ok and "approved PRD" in r.error
    r = tool(c, "update_prd", change_summary="first", problem="Leaderboards are compiled by hand.")
    assert not r.ok and "affected users" in r.error
    r = tool(c, "update_prd", change_summary="first", problem="Leaderboards are compiled by hand.",
             affected_users="Ops managers (6).")
    assert r.ok and not r.data["ready_for_approval"]
    assert any("success metric" in b for b in r.data["blockers"])
    r = tool(c, "request_approval", summary="Please approve the weekly leaderboard export PRD.")
    assert not r.ok and "acceptance criteria" in r.error
    r = tool(c, "update_prd", change_summary="metric + AC", success_metrics=["Prep time 1 h -> 5 min per week"],
             acceptance_criteria=["File every Monday 08:00 IST"])
    assert r.ok and r.data["ready_for_approval"] and r.data["version"] == 2
    r = tool(c, "request_approval", summary="Please approve the weekly leaderboard export PRD.")
    assert r.ok
    db = SessionLocal()
    try:
        appr = db.get(Approval, r.data["approval_id"])
        with pytest.raises(PermissionError):
            product.decide_approval(db, appr, user(db, "vikram@credresolve.dev"), approve=True, reason="")
        product.decide_approval(db, appr, user(db, "meera@credresolve.dev"), approve=True, reason="ok")
        db.commit()
        with pytest.raises(ValueError, match="already approved"):
            product.decide_approval(db, appr, user(db, "meera@credresolve.dev"), approve=True, reason="")
    finally:
        db.close()
    r = tool(c, "create_ticket", title="Build the export", description="Build the weekly export job now.",
             acceptance_criteria=["File every Monday"], depends_on=["ENG-999"])
    assert not r.ok and "Unknown ticket" in r.error
    r = tool(c, "create_ticket", title="Build the export", description="Build the weekly export job now.",
             acceptance_criteria=["File every Monday"])
    assert r.ok and get_case(c).stage == "tracking"


def test_a_new_prd_version_expires_the_pending_approval(pcase):
    c = pcase["id"]
    tool(c, "update_prd", change_summary="first version", problem="Manual leaderboards.", affected_users="Ops managers.",
         success_metrics=["1 h -> 5 min"], acceptance_criteria=["Monday 08:00"])
    assert tool(c, "request_approval", summary="Please approve the leaderboard export PRD v1.").ok
    db = SessionLocal()
    try:
        case = db.get(Case, c)
        product.build_prd_version(db, case, sections={"edge_cases": ["Public holidays"]}, change_summary="edge case")
        db.commit()
        [appr] = rows(Approval, c)
        assert appr.status == "expired" and "v2" in appr.reason
    finally:
        db.close()


# --------------------------------------------------------------------------- API
@pytest.fixture
def no_dispatch(monkeypatch):
    calls = []
    monkeypatch.setattr("app.api.product.dispatch", lambda cid, trigger, **kw: calls.append((cid, trigger)))
    return calls


def test_conflict_and_approval_endpoints(client, pcase, no_dispatch):
    c = pcase["id"]
    assert tool(c, "raise_conflict", topic="export.frequency", new_statement="Daily at 07:00 IST.",
                source_message_id=pcase["priya_msg"], summary="Priya (Ops) wants it daily; Rahul agreed weekly.").ok
    ananya, priya, meera, vikram = (login(client, f"{n}@credresolve.dev") for n in ("ananya", "priya", "meera",
                                                                                     "vikram"))
    view = client.get(f"/api/cases/{c}/product", headers=ananya).json()
    [conf] = view["conflicts"]
    assert conf["existing"]["source_user"]["name"] == "Rahul Verma" and conf["incoming"]["source_user"]["name"] == \
        "Priya Sharma"
    assert any(x["id"] == conf["id"] for x in client.get("/api/conflicts", headers=meera).json())
    assert client.get("/api/inbox/summary", headers=ananya).json()["conflicts"] >= 1

    body = {"outcome": "accept_new", "rationale": "Ops runs daily standups; weekly is too slow."}
    assert client.post(f"/api/conflicts/{conf['id']}/resolve", json=body, headers=priya).status_code == 403
    r = client.post(f"/api/conflicts/{conf['id']}/resolve", json=body, headers=ananya)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "resolved" and r.json()["winning"]["statement"] == "Daily at 07:00 IST."
    assert client.post(f"/api/conflicts/{conf['id']}/resolve", json=body, headers=ananya).status_code == 409
    assert no_dispatch == [(c, "conflict_resolved")]
    assert [d.status for d in rows(Decision, c)] == ["superseded", "agreed"]

    tool(c, "update_prd", change_summary="first version", problem="Manual leaderboards.", affected_users="Ops managers.",
         success_metrics=["1 h -> 5 min"], acceptance_criteria=["Daily 07:00"])
    appr_id = tool(c, "request_approval", summary="Please approve the daily leaderboard export PRD.").data[
        "approval_id"]
    inbox = client.get("/api/approvals", headers=meera).json()
    mine = next(a for a in inbox if a["id"] == appr_id)
    assert mine["can_decide"] and mine["prd"]["version"] == 1 and mine["case_id"] == c
    assert not next(a for a in client.get("/api/approvals", headers=ananya).json() if a["id"] == appr_id)["can_decide"]
    assert client.post(f"/api/approvals/{appr_id}/decide", json={"decision": "approve"},
                       headers=vikram).status_code == 403
    assert client.post(f"/api/approvals/{appr_id}/decide", json={"decision": "reject", "reason": ""},
                       headers=meera).status_code == 422
    r = client.post(f"/api/approvals/{appr_id}/decide", json={"decision": "reject",
                                                              "reason": "Add the holiday edge case."}, headers=meera)
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    assert get_case(c).stage == "product"
    assert rows(PRD, c)[-1].status == "changes_requested"
    diff = client.get(f"/api/cases/{c}/prd/diff?from_version=1&to_version=1", headers=ananya)
    assert diff.status_code == 200 and not any(s["changed"] for s in diff.json()["sections"])


def test_policy_approval_resumes_the_tool_call(client, monkeypatch):
    """A tool that needs approval pauses the case; once approved, the next run may call it exactly once."""
    original = PolicyEngine.tool_rule
    monkeypatch.setattr(PolicyEngine, "tool_rule", lambda self, n: {"approval": "required", "approver_role":
                        "engineer"} if n == "notify" else original(self, n))
    cid = new_case("Please tell engineering about the outage.")
    call = {"tool_calls": [{"name": "notify", "args": {"role": "engineer", "title": "Outage reported"}}]}
    set_router(LLMRouter(FakeProvider([call])))
    try:
        run_sync(cid, "message")
    finally:
        set_router(None)
    [appr] = rows(Approval, cid)
    assert appr.kind == "tool_call" and get_case(cid).stage == "awaiting_approval"
    db = SessionLocal()
    try:
        product.decide_approval(db, db.get(Approval, appr.id), user(db, "vikram@credresolve.dev"), approve=True,
                                reason="Go ahead")
        db.commit()
    finally:
        db.close()
    assert get_case(cid).stage == "intake"
    set_router(LLMRouter(FakeProvider([call, call, {"text": "Done."}])))
    try:
        run_sync(cid, "approval")
    finally:
        set_router(None)
    statuses = [s.result_status for s in rows(AgentStep, cid) if s.tool_name == "notify"]
    assert statuses == ["needs_approval", "ok", "needs_approval"]  # one approval = one call
