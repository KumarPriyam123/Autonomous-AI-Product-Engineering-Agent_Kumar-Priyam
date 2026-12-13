"""Investigation and fix tools: guard rails, evidence, knowledge ranking."""
import json

import pytest

from app.agent.tools import registry
from app.db import SessionLocal
from app.demo import scripted
from app.knowledge import search as ksearch
from app.models import Case, Evidence, FixAttempt

from .test_orchestrator import new_case


@pytest.fixture
def ctx(client):
    db = SessionLocal()
    cid = new_case("Investigation tool test case")
    case = db.get(Case, cid)
    case.type, case.stage = "bug", "fixing"
    db.commit()
    yield registry.ToolContext(db=db, case=case, actor=case.requester)
    db.close()


def run(ctx, name, **args):
    out = registry.execute(ctx, name, args)
    ctx.db.commit()
    return out


# ------------------------------------------------------------------ knowledge
def test_current_rule_outranks_outdated_doc(client):
    db = SessionLocal()
    try:
        hits = ksearch.search(db, "when can agents call customers calling hours", limit=8)
        assert hits[0].item.kind == "business_rule" and not hits[0].outdated
        old = [h for h in hits if "2021" in h.item.title]
        assert old and old[0].outdated and hits.index(old[0]) > 0
        assert "OUTDATED" in old[0].brief()["warning"]
        rule, others = ksearch.current_rule(db, "calling hours")
        assert "RBI" in rule.item.title and any(h.outdated for h in others)
    finally:
        db.close()


def test_bm25_ranks_the_specific_document_first(client):
    db = SessionLocal()
    try:
        assert "metric" in ksearch.search(db, "dashboard collected amount reversals")[0].item.title.lower()
        assert ksearch.search(db, "zzz qqq") == []
    finally:
        db.close()


# ------------------------------------------------------------------ evidence + read-only access
def test_investigation_tools_store_evidence(ctx):
    out = run(ctx, "call_api_readonly", path="/api/emi/schedule?total=1000&n=3")
    assert out.ok and out.evidence_id and out.for_model()["evidence_id"] == out.evidence_id
    e = ctx.db.get(Evidence, out.evidence_id)
    assert e.tool == "call_api_readonly" and "999.99" in e.output and e.summary.startswith("GET")


def test_sql_is_select_only_and_masks_pii(ctx):
    for bad in ["DELETE FROM payments", "SELECT 1; DROP TABLE payments", "PRAGMA table_info(payments)",
                "WITH x AS (SELECT 1) INSERT INTO agents VALUES (99,'x','y','z')"]:
        out = run(ctx, "query_db_readonly", sql=bad)
        assert not out.ok, bad
    out = run(ctx, "query_db_readonly", sql="SELECT id, phone AS p, upper(customer_name) n FROM accounts LIMIT 3")
    assert out.ok and all(r[1] is None and r[2] is None for r in out.data["rows"])
    assert "accounts.phone" in out.data["masked_columns"]
    out = run(ctx, "query_db_readonly", sql="SELECT * FROM payments")
    assert out.data["row_count"] == 200 and out.data["truncated"]


def test_file_tools_cannot_see_the_answer_key_or_leave_the_sandbox(ctx):
    for p in ["SEEDED_ISSUES.md", "../../backend/app/config.py", "/etc/passwd", "data/collectx.db"]:
        assert not run(ctx, "read_file", path=p).ok, p
    out = run(ctx, "search_code", pattern="reversed")
    assert out.ok and all("SEEDED" not in m["path"] for m in out.data["matches"])


def test_logs_aggregate_by_field(ctx):
    out = run(ctx, "query_logs", module="dialer", event="connect.slow", group_by="carrier", ist_hour_from=17,
              ist_hour_to=19)
    assert out.ok and list(out.data["groups"]) == ["TelcoB"] and out.data["groups"]["TelcoB"]["avg_connect_ms"] > 6000


def test_config_and_history(ctx):
    out = run(ctx, "get_config", file="whatsapp.yaml")
    assert out.data["values"]["template"] == "payment_reminder_v2"
    hist = run(ctx, "get_config_history", file="whatsapp.yaml")
    assert hist.data["changes"][-1]["changed_by"] == "intern.deploy"


# ------------------------------------------------------------------ fix guard rails
def test_fix_guard_rails(ctx):
    weaken = run(ctx, "propose_fix", summary="make the test pass by deleting it", edits=[
        {"path": "tests/test_emi.py", "search": "    assert round(sum(emi.split_amount(total, n)), 2) <= total\n",
         "replace": "    pass\n"}])
    assert not weaken.ok and "never weakened" in weaken.error
    cfg = run(ctx, "propose_fix", summary="widen the calling window in config", edits=[
        {"path": "config/calling_hours.yaml", "search": 'end: "19:00"', "replace": 'end: "21:00"'}])
    assert not cfg.ok and "approval" in cfg.error
    missing = run(ctx, "propose_fix", summary="edit text that is not there", edits=[
        {"path": "collectx/emi.py", "search": "nope nope", "replace": "x"}])
    assert not missing.ok and "not found" in missing.error
    assert not run(ctx, "open_pr", title="Nothing passed yet here", description="should be refused by the tool").ok


def test_fix_may_insert_a_test_between_existing_ones(ctx):
    # the live model anchors on the boundary between two tests and puts its new test in the middle; the replacement
    # then doesn't contain the search text verbatim, but every original line survives, so it is an addition
    out = run(ctx, "propose_fix", summary="add a regression test for the paisa shortfall", edits=[
        {"path": "collectx/emi.py", "search": scripted.EMI_SEARCH, "replace": scripted.EMI_REMAINDER},
        {"path": "tests/test_emi.py",
         "search": "        emi.split_amount(100, 0)\n\n\ndef test_allocate_payment_oldest_first():",
         "replace": "        emi.split_amount(100, 0)\n\n\ndef test_schedule_sums_to_total():\n"
                    "    assert round(sum(emi.split_amount(1000, 3)), 2) == 1000\n\n\n"
                    "def test_allocate_payment_oldest_first():"}])
    assert out.ok, out.error


def test_fix_may_not_change_an_existing_assertion(ctx):
    out = run(ctx, "propose_fix", summary="loosen the overcharge check", edits=[
        {"path": "tests/test_emi.py",
         "search": "    assert round(sum(emi.split_amount(total, n)), 2) <= total",
         "replace": "    assert round(sum(emi.split_amount(total, n)), 2) <= total + 0.01  # tolerance\n"
                    "    assert True"}])
    assert not out.ok and "never weakened" in out.error and "<= total" in out.error


def test_attempt_limit_is_enforced(ctx):
    for i in range(3):
        assert run(ctx, "propose_fix", summary=f"attempt number {i}", edits=[
            {"path": "collectx/emi.py", "search": scripted.EMI_SEARCH, "replace": scripted.EMI_REMAINDER}]).ok
        ctx.db.query(FixAttempt).filter_by(case_id=ctx.case.id, attempt_no=i + 1).update({"status": "failed"})
        ctx.db.commit()
    fourth = run(ctx, "propose_fix", summary="one more try", edits=[
        {"path": "collectx/emi.py", "search": scripted.EMI_SEARCH, "replace": scripted.EMI_REMAINDER}])
    assert not fourth.ok and "limit of 3" in fourth.error


def test_run_tests_reports_failing_assertion(ctx):
    assert run(ctx, "propose_fix", summary="round each instalment up", edits=[
        {"path": "collectx/emi.py", "search": "from __future__ import annotations\n",
         "replace": "from __future__ import annotations\n\nimport math\n"},
        {"path": "collectx/emi.py", "search": scripted.EMI_SEARCH, "replace": scripted.EMI_ROUND_UP}]).ok
    out = run(ctx, "run_tests")
    assert out.ok and out.data["passed"] is False and out.data["attempts_left"] == 2
    assert "test_schedule_never_overcharges" in out.data["failures"]
    assert json.dumps(out.data)  # serialisable for the model
