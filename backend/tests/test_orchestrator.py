"""Agent loop behaviour, driven by scripted FakeProvider responses (no network, no key)."""
import pytest
from sqlalchemy import select

from app.agent import context
from app.agent.dispatch import run_sync
from app.config import get_settings
from app.core import faults
from app.db import SessionLocal
from app.llm.base import LLMError
from app.llm.fake import FakeProvider
from app.llm.router import LLMRouter, set_router
from app.models import AgentRun, AgentStep, Case, CaseFact, Classification, Feedback, Message, Notification, User

from .conftest import login


@pytest.fixture
def fake(client):
    provider = FakeProvider()
    set_router(LLMRouter(provider))
    yield provider
    set_router(None)


def new_case(text="The collection dashboard is showing incorrect numbers.", email="priya@credresolve.dev") -> int:
    db = SessionLocal()
    try:
        user = db.execute(select(User).where(User.email == email)).scalar_one()
        n = db.query(Case).count()
        case = Case(key=f"CR-T{n + 1:03d}", title=text[:80], requester_id=user.id)
        db.add(case)
        db.flush()
        db.add(Message(case_id=case.id, author_type="user", author_id=user.id, content=text))
        db.commit()
        return case.id
    finally:
        db.close()


def add_user_message(case_id: int, text: str) -> None:
    db = SessionLocal()
    try:
        case = db.get(Case, case_id)
        db.add(Message(case_id=case_id, author_type="user", author_id=case.requester_id, content=text))
        db.commit()
    finally:
        db.close()


def rows(model, case_id):
    db = SessionLocal()
    try:
        return list(db.execute(select(model).where(model.case_id == case_id).order_by(model.id)).scalars())
    finally:
        db.close()


def get_case(case_id) -> Case:
    db = SessionLocal()
    try:
        return db.get(Case, case_id)
    finally:
        db.close()


def tool_results_seen(provider: FakeProvider, call_index: int) -> list[dict]:
    """Tool results the model received in a given generate() call."""
    out = []
    for t in provider.calls[call_index]["turns"]:
        for r in t.tool_results:
            out.append({"name": r.name, **r.content})
    return out


ASK_EXPECTED = {"name": "ask_user", "args": {
    "why": "Need the expected value to know what 'incorrect' means.",
    "preamble": "I checked the dashboard metric definitions.",
    "questions": [{"text": "Which number looks wrong, and what did you expect it to be?",
                   "fact_key": "expected_value", "options": ["Total collected", "Accounts paid"]}]}}


def test_intake_turn_records_facts_and_asks_one_question(fake):
    cid = new_case()
    fake.push({"tool_calls": [
        {"name": "record_fact", "args": {"key": "affected_screen", "value": "collection dashboard",
                                         "confidence": 0.9, "source_type": "message"}},
        ASK_EXPECTED,
    ], "tokens_in": 1200, "tokens_out": 80})
    run_sync(cid, "message")

    msgs = rows(Message, cid)
    q = msgs[-1]
    assert q.author_type == "agent" and q.meta["kind"] == "question"
    assert q.meta["questions"][0]["fact_key"] == "expected_value"
    assert "Which number looks wrong" in q.content

    facts = rows(CaseFact, cid)
    assert [f.key for f in facts] == ["affected_screen"]

    steps = rows(AgentStep, cid)
    kinds = [(s.kind, s.tool_name) for s in steps]
    assert kinds == [("llm", ""), ("tool", "record_fact"), ("tool", "ask_user")]
    assert steps[0].tokens_in == 1200 and steps[0].cost_usd > 0
    assert steps[2].reasoning.startswith("Need the expected value")
    assert "why" not in steps[2].tool_args  # stripped before validation

    case = get_case(cid)
    assert case.cost_usd > 0 and case.tokens_in == 1200 and not case.agent_busy
    run = rows(AgentRun, cid)[-1]
    assert run.status == "done" and run.stop_reason == "ask_user"

    # system prompt carries structured state before the transcript
    system = fake.calls[0]["system"]
    assert "STAGE: intake" in system and "=== CASE STATE" in system
    assert "team: Collections Ops" in system


def test_redundant_question_is_blocked_and_fed_back(fake):
    cid = new_case()
    fake.push({"tool_calls": [ASK_EXPECTED]})
    run_sync(cid, "message")
    add_user_message(cid, "Total collected for 10 Dec shows 4.2 lakh but the ledger says 3.9 lakh.")

    # model asks the same thing again (different wording, same fact) -> blocked; then it recovers
    again = {"name": "ask_user", "args": {"questions": [
        {"text": "What value did you expect to see instead?", "fact_key": "expected_value"}]}}
    fake.push({"tool_calls": [again]},
              {"tool_calls": [{"name": "record_fact", "args": {"key": "expected_value", "value": "3.9 lakh (ledger)",
                                                               "confidence": 0.9}}]},
              {"text": "Thanks, that's clear. I'll compare the dashboard with the ledger for 10 Dec."})
    before = len(fake.calls)
    run_sync(cid, "message")

    steps = [s for s in rows(AgentStep, cid) if s.tool_name == "ask_user"]
    assert steps[-1].result_status == "error"
    seen = tool_results_seen(fake, before + 1)
    assert any("Redundant question blocked" in r.get("error", "") for r in seen)
    assert rows(Message, cid)[-1].meta["kind"] == "reply"

    # and once a fact is known with confidence, asking for it is blocked too
    fake.push({"tool_calls": [{"name": "ask_user", "args": {"questions": [
        {"text": "Can you confirm the ledger figure?", "fact_key": "expected_value"}]}}]},
        {"text": "ok"})
    n = len(fake.calls)
    run_sync(cid, "manual")
    assert any("already known" in r.get("error", "") for r in tool_results_seen(fake, n + 1))


def test_policy_denial_is_fed_back_to_the_model(fake):
    cid = new_case("Please fix the EMI rounding bug and open a PR.")
    fake.push({"tool_calls": [{"name": "open_pr", "args": {"title": "fix"}}]},
              {"tool_calls": [{"name": "run_shell", "args": {"cmd": "ls"}}]},
              {"text": "I need to understand the problem first."})
    run_sync(cid, "message")
    steps = rows(AgentStep, cid)
    denied = [s for s in steps if s.result_status == "denied"]
    assert [s.tool_name for s in denied] == ["open_pr", "run_shell"]
    assert "not a tool you have" in denied[0].result_preview or "not available" in denied[0].result_preview
    errors = [r["error"] for r in tool_results_seen(fake, 1)]
    assert errors and errors[0].startswith("Denied by policy")
    # offered tools never include production writes
    offered = {t.name for t in fake.calls[0]["tools"]}
    assert "ask_user" in offered and "run_shell" not in offered and "merge_pr" not in offered


def test_classification_history_is_kept_and_stage_moves(fake):
    cid = new_case("Agents can't call customers after 7 pm, the dialer blocks it. Looks like a bug.")
    fake.push({"tool_calls": [{"name": "set_classification", "args": {
        "label": "bug", "confidence": 0.6, "rationale": "Requester reports the dialer blocking calls.",
        "sufficiency": "Known: what is blocked and when. Unknown: whether intended. Enough to investigate."}}]},
        {"text": "This looks like a dialer bug; I'm investigating."})
    run_sync(cid, "message")
    assert get_case(cid).stage == "investigating" and get_case(cid).type == "bug"

    # same label again without a reason is refused
    fake.push({"tool_calls": [{"name": "set_classification", "args": {
        "label": "bug", "confidence": 0.7, "rationale": "Still a bug I think.", "sufficiency": "Same as before."}}]},
        {"tool_calls": [{"name": "set_classification", "args": {
            "label": "config", "confidence": 0.9, "trigger": "new_fact", "alt_label": "bug",
            "rationale": "The RBI rule (authority 95) forbids calls after 19:00; the dialer enforces it on purpose.",
            "sufficiency": "Rule and config agree; no code defect."}}]},
        {"text": "Good news: this is intended behaviour required by the RBI calling-hours rule."})
    run_sync(cid, "manual")

    cls = rows(Classification, cid)
    assert [c.label for c in cls] == ["bug", "config"]
    assert cls[0].superseded_by == cls[1].id and cls[1].superseded_by is None
    assert cls[1].trigger == "new_fact" and cls[1].version == 2
    assert get_case(cid).type == "config"
    sys_msgs = [m for m in rows(Message, cid) if m.meta.get("kind") == "classification"]
    assert sys_msgs[-1].meta["previous_label"] == "bug" and sys_msgs[-1].meta["label"] == "config"
    refused = [s for s in rows(AgentStep, cid) if s.tool_name == "set_classification" and s.result_status == "error"]
    assert len(refused) == 1
    # sufficiency is kept as a fact (superseded on reclassification)
    assert [f.value for f in rows(CaseFact, cid) if f.key == "sufficiency" and f.status == "active"] == [
        "Rule and config agree; no code defect."]


def test_step_budget_escalates_with_a_message(fake):
    cid = new_case()
    i = {"n": 0}

    def busy(system, turns, tools):
        i["n"] += 1
        return {"tool_calls": [{"name": "record_fact", "args": {"key": f"note_{i['n']}", "value": "x",
                                                                "confidence": 0.5}}]}

    set_router(LLMRouter(FakeProvider(script=busy)))
    run_sync(cid, "message")
    case = get_case(cid)
    assert case.stage == "escalated"
    last = rows(Message, cid)[-1]
    assert last.meta["kind"] == "escalation" and "step budget" in last.meta["reason"]
    assert "maximum of 40" in last.content
    assert rows(AgentRun, cid)[-1].status == "budget"
    db = SessionLocal()
    try:
        assert db.query(Notification).filter_by(case_id=cid, kind="escalation").count() >= 1
    finally:
        db.close()


def test_cost_budget_escalates_before_calling_the_model(fake):
    cid = new_case()
    db = SessionLocal()
    db.get(Case, cid).cost_usd = 5.0
    db.commit()
    db.close()
    run_sync(cid, "message")
    assert fake.calls == []
    assert get_case(cid).stage == "escalated"
    assert rows(Message, cid)[-1].meta["reason"] == "case budget reached"
    # a later message on an escalated, over-budget case gets an acknowledgement, not silence
    add_user_message(cid, "any update?")
    run_sync(cid, "message")
    assert rows(Message, cid)[-1].meta.get("repeat") is True


def test_malformed_output_is_repaired(fake):
    cid = new_case()
    fake.push({"text": '{"tool_call": "ask_user", "args": {'},
              {"text": "Which number on the dashboard looks wrong?"})
    run_sync(cid, "message")
    steps = rows(AgentStep, cid)
    assert steps[0].result_status == "malformed"
    assert "MALFORMED" not in rows(Message, cid)[-1].content
    assert rows(Message, cid)[-1].content == "Which number on the dashboard looks wrong?"
    repair = fake.calls[1]["turns"][-1].text
    assert "could not be used" in repair


def test_llm_malformed_fault_flag_and_repeated_garbage_escalates(fake):
    cid = new_case()
    db = SessionLocal()
    faults.set_flag(db, "llm_malformed", True)
    db.commit()
    try:
        fake.push({"text": "Thanks. Which screen?"})
        run_sync(cid, "message")
        steps = rows(AgentStep, cid)
        assert "fault: llm_malformed" in steps[0].model and steps[0].result_status == "malformed"
        assert rows(Message, cid)[-1].content == "Thanks. Which screen?"
    finally:
        faults.set_flag(db, "llm_malformed", False)
        db.commit()
        db.close()

    cid2 = new_case()
    fake.push({"text": ""}, {"text": "{}"}, {"text": "```json {}"})
    run_sync(cid2, "message")
    assert get_case(cid2).stage == "escalated"
    assert rows(Message, cid2)[-1].meta["reason"] == "malformed model output"


def test_llm_outage_escalates_instead_of_failing_silently(fake, monkeypatch):
    cid = new_case()

    class Down:
        name = "down"

        def generate(self, **kw):
            raise ConnectionError("503 from provider")

    monkeypatch.setattr(get_settings(), "llm_max_retries", 1)
    set_router(LLMRouter(Down()))
    run_sync(cid, "message")
    case = get_case(cid)
    assert case.stage == "escalated" and not case.agent_busy
    last = rows(Message, cid)[-1]
    assert last.meta["reason"] == "AI model unavailable" and last.meta["to_role"] == "admin"
    assert isinstance(LLMError("x"), RuntimeError)


def test_injected_tool_fault_is_reported_to_the_model(fake):
    cid = new_case()
    db = SessionLocal()
    faults.set_flag(db, "tool_error:find_similar_cases", True, {"error": "search index offline"})
    db.commit()
    try:
        fake.push({"tool_calls": [{"name": "find_similar_cases", "args": {"query": "dashboard numbers"}}]},
                  {"text": "Similar-case search is down; continuing without it."})
        run_sync(cid, "message")
        err = tool_results_seen(fake, 1)[0]["error"]
        assert "search index offline" in err
    finally:
        faults.set_flag(db, "tool_error:find_similar_cases", False)
        db.commit()
        db.close()


def test_human_override_is_recorded_and_respected(fake, client):
    cid = new_case("Dashboard collected amount is wrong for 10 Dec.")
    fake.push({"tool_calls": [{"name": "set_classification", "args": {
        "label": "config", "confidence": 0.55, "rationale": "Might be a cache setting.",
        "sufficiency": "Known: screen and date. Unknown: cause."}}]}, {"text": "Looking into the cache settings."})
    run_sync(cid, "message")

    priya = login(client, "priya@credresolve.dev")
    vikram = login(client, "vikram@credresolve.dev")
    body = {"label": "bug", "reason": "Ledger and dashboard disagree for the same day; that's a defect."}
    assert client.post(f"/api/cases/{cid}/classification/override", json=body, headers=priya).status_code == 403

    fake.push({"text": "Understood, treating it as a bug."})
    r = client.post(f"/api/cases/{cid}/classification/override", json=body, headers=vikram)
    assert r.status_code == 201, r.text
    assert r.json()["decided_by"] == "human" and r.json()["trigger"] == "human_override"
    assert client.post(f"/api/cases/{cid}/classification/override", json=body, headers=vikram).status_code == 409

    fb = rows(Feedback, cid)
    assert fb and fb[0].verdict == "correction" and "config -> bug" in fb[0].correction
    detail = client.get(f"/api/cases/{cid}", headers=vikram).json()
    assert detail["type"] == "bug" and [c["label"] for c in detail["classifications"]] == ["config", "bug"]

    # the agent may not flip a human decision back without evidence
    import time
    for _ in range(100):  # wait for the background re-plan run triggered by the override
        if not get_case(cid).agent_busy and len(rows(AgentRun, cid)) >= 2:
            break
        time.sleep(0.05)
    fake.push({"tool_calls": [{"name": "set_classification", "args": {
        "label": "config", "confidence": 0.6, "trigger": "new_fact", "rationale": "I still think it's config.",
        "sufficiency": "Same facts."}}]}, {"text": "ok"})
    n = len(fake.calls)
    run_sync(cid, "manual")
    assert any("A human" in r.get("error", "") for r in tool_results_seen(fake, n + 1))
    assert get_case(cid).type == "bug"


def test_context_puts_state_first_and_trims_old_messages(fake, monkeypatch):
    cid = new_case()
    for i in range(30):
        add_user_message(cid, f"extra detail number {i} " + "lorem " * 40)
    monkeypatch.setattr(get_settings(), "context_max_messages", 10)
    db = SessionLocal()
    try:
        case = db.get(Case, cid)
        ctx = context.build(db, case)
        assert ctx.messages_total == 31 and ctx.messages_included == 10
        assert "earlier messages omitted" in ctx.turns[0].text
        assert ctx.turns[-1].role == "user" and "extra detail number 29" in ctx.turns[-1].text
        assert ctx.system.index("=== CASE STATE") < len(ctx.system)
        assert "Collection dashboard metric definitions" in ctx.system  # relevant knowledge title
    finally:
        db.close()
