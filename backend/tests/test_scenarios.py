"""Scenarios 1, 3 and 5 end to end: real loop, policy, tools and sandbox; scripted model decisions."""
import json

import httpx

from app.agent.dispatch import run_sync
from app.config import get_settings
from app.core import faults
from app.db import SessionLocal
from app.demo import scripted
from app.integrations import github
from app.llm.fake import FakeProvider
from app.llm.router import LLMRouter, set_router
from app.models import AgentStep, Classification, Evidence, FixAttempt, Hypothesis, Message, Notification

from .test_orchestrator import get_case, new_case, rows


def play(case_id: int, items) -> None:
    set_router(LLMRouter(FakeProvider(script=scripted.Steps(items))))
    try:
        run_sync(case_id, "message")
    finally:
        set_router(None)


def denied_or_failed(case_id: int) -> list[AgentStep]:
    return [s for s in rows(AgentStep, case_id) if s.result_status in ("denied", "error")]


def test_scenario_1_dashboard_bug_is_fixed_with_a_pr(client):
    cid = new_case(scripted.SCENARIO_1_MESSAGE)
    play(cid, scripted.scenario_1(cid))
    assert denied_or_failed(cid) == [], [(s.tool_name, s.result_preview) for s in denied_or_failed(cid)]
    case = get_case(cid)
    assert case.stage == "tracking" and case.type == "bug"

    ev = rows(Evidence, cid)
    api = [json.loads(e.output)["response"] for e in ev if e.tool == "call_api_readonly"]
    assert api[0]["collected_amount"] != api[1]["collected_amount"]  # dashboard vs ledger reproduced
    assert all(h.status == "confirmed" and h.evidence_for for h in rows(Hypothesis, cid))

    [fix] = rows(FixAttempt, cid)
    assert fix.test_passed and fix.status == "pr_local"
    assert "+5 hours" in fix.diff and "test_summary_follows_ledger_rules" in fix.diff
    kinds = [m.meta.get("kind") for m in rows(Message, cid)]
    assert "finding" in kinds and "pr" in kinds
    assert (get_settings().patches_dir / f"{case.key}-attempt1.patch").exists()
    # the real sandbox code is untouched (fixes only ever run in a temp copy)
    assert "WHERE date(paid_at) = ?" in (get_settings().sandbox_dir / "collectx/dashboard.py").read_text()


def test_scenario_3_calling_hours_is_reclassified_to_config_without_code_change(client):
    cid = new_case(scripted.SCENARIO_3_MESSAGE)
    play(cid, scripted.scenario_3(cid))
    assert denied_or_failed(cid) == []
    case = get_case(cid)
    assert case.type == "config" and case.stage == "validating"
    history = rows(Classification, cid)
    assert [c.label for c in history] == ["bug", "config"]
    assert history[-1].trigger == "evidence" and len(history[-1].evidence_ids) == 3
    assert rows(FixAttempt, cid) == []
    tools = {e.tool for e in rows(Evidence, cid)}
    assert {"get_config", "get_config_history", "get_business_rule", "query_logs"} <= tools
    rule = next(e for e in rows(Evidence, cid) if e.tool == "get_business_rule")
    out = json.loads(rule.output)
    assert "RBI" in out["rule"]["title"] and any(d["outdated"] for d in out["do_not_use"])
    finding = [m for m in rows(Message, cid) if m.meta.get("kind") == "finding"][-1]
    assert finding.meta["outcome"] == "no_code_change" and "COMP-2022-031" in finding.content


def test_scenario_5_failed_attempt_then_remainder_fix(client):
    cid = new_case(scripted.SCENARIO_5_MESSAGE, email="rahul@credresolve.dev")
    play(cid, scripted.scenario_5(cid))
    attempts = rows(FixAttempt, cid)
    assert [a.test_passed for a in attempts] == [False, True]
    assert "test_schedule_never_overcharges" in attempts[0].test_output
    assert attempts[1].status == "pr_local" and get_case(cid).stage == "tracking"


def test_scenario_5_forced_failures_escalate_after_three_attempts(client):
    cid = new_case(scripted.SCENARIO_5_MESSAGE, email="rahul@credresolve.dev")
    db = SessionLocal()
    faults.set_flag(db, "force_test_failure", True)
    db.commit()
    try:
        play(cid, scripted.scenario_5(cid, forced_failure=True))
    finally:
        faults.set_flag(db, "force_test_failure", False)
        db.commit()
        db.close()
    attempts = rows(FixAttempt, cid)
    assert len(attempts) == 3 and not any(a.test_passed for a in attempts)
    case = get_case(cid)
    assert case.stage == "escalated"
    esc = rows(Message, cid)[-1]
    assert esc.meta["kind"] == "escalation" and esc.meta["to_role"] == "engineer"
    assert "I tried 3 fixes" in esc.content and "Root cause" in esc.content
    db = SessionLocal()
    try:
        assert db.query(Notification).filter_by(case_id=cid, kind="escalation").count() >= 1
    finally:
        db.close()


def test_open_pr_uses_github_rest_when_a_token_is_set(client, monkeypatch):
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append((req.method, req.url.path))
        p = req.url.path
        if p.endswith("/git/ref/heads/main"):
            return httpx.Response(200, json={"object": {"sha": "base"}})
        if "/git/commits/" in p:
            return httpx.Response(200, json={"tree": {"sha": "tree0"}})
        if p.endswith("/git/blobs"):
            return httpx.Response(201, json={"sha": "blob1"})
        if p.endswith("/git/trees"):
            body = json.loads(req.content)
            assert all(t["path"].startswith("sandbox/collectx/") for t in body["tree"])
            return httpx.Response(201, json={"sha": "tree1"})
        if p.endswith("/git/commits"):
            return httpx.Response(201, json={"sha": "c1"})
        if p.endswith("/git/refs"):
            return httpx.Response(201, json={})
        if p.endswith("/pulls"):
            body = json.loads(req.content)
            assert body["base"] == "main" and "Evidence" in body["body"]
            return httpx.Response(201, json={"number": 42, "html_url": "https://github.com/o/r/pull/42"})
        return httpx.Response(404)

    monkeypatch.setattr(get_settings(), "github_token", "test-token")
    github.set_transport(httpx.MockTransport(handler))
    try:
        cid = new_case(scripted.SCENARIO_1_MESSAGE)
        play(cid, scripted.scenario_1(cid))
    finally:
        github.set_transport(None)
    [fix] = rows(FixAttempt, cid)
    assert fix.status == "pr_open" and fix.pr_url.endswith("/pull/42")
    assert ("POST", "/repos/" + get_settings().github_repo + "/pulls") in calls
    pr_msg = [m for m in rows(Message, cid) if m.meta.get("kind") == "pr"][-1]
    assert "PR #42" in pr_msg.content


def test_investigation_endpoint(client):
    from .conftest import login

    cid = new_case(scripted.SCENARIO_3_MESSAGE)
    play(cid, scripted.scenario_3(cid))
    r = client.get(f"/api/cases/{cid}/investigation", headers=login(client, "vikram@credresolve.dev"))
    assert r.status_code == 200
    body = r.json()
    assert len(body["hypotheses"]) == 2 and len(body["evidence"]) == 5 and body["max_fix_attempts"] == 3
