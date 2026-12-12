"""Scripted stand-in for the model: replays Scenarios 1, 3 and 5 without a Gemini key.

These scripts drive the *real* agent loop, policy engine and tools against the real
sandbox; only the model's decisions are pre-written. They exist for unit tests and
for showing the UI offline. They are never used to produce evaluation results:
evals run the real model (Phase 7).

Each script is a list of model turns. An item can be a callable, evaluated when it
is reached, so it can cite ids (evidence, hypotheses) created by earlier tool calls.
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

from sqlalchemy import select

from ..db import SessionLocal
from ..models import Evidence, Hypothesis

Item = dict[str, Any] | Callable[[], dict[str, Any]]


# Seconds to wait before each scripted model turn. 0 for the CLI and tests; the in-app demo
# panel sets it per thread so a viewer can watch the agent work step by step.
_pace = threading.local()


def set_pace(seconds: float) -> None:
    _pace.seconds = max(0.0, seconds)


def pace() -> None:
    s = getattr(_pace, "seconds", 0.0)
    if s:
        time.sleep(s)


class Steps:
    """FakeProvider script: pops the next scripted turn on every model call."""

    def __init__(self, items: list[Item]):
        self.items = list(items)

    def __call__(self, system, turns, tools) -> dict[str, Any]:
        if not self.items:
            return {"text": "(scripted demo: no more steps)"}
        pace()
        item = self.items.pop(0)
        return item() if callable(item) else item


def call(name: str, why: str = "", **args: Any) -> dict[str, Any]:
    return {"name": name, "args": {**args, **({"why": why} if why else {})}}


def turn(*calls: dict[str, Any], text: str = "") -> dict[str, Any]:
    return {"tool_calls": list(calls), "text": text}


def ev(case_id: int, tool: str, nth: int = -1) -> int:
    """Id of the nth evidence row a tool produced on a case (-1 = latest)."""
    db = SessionLocal()
    try:
        ids = list(db.execute(select(Evidence.id).where(Evidence.case_id == case_id, Evidence.tool == tool)
                              .order_by(Evidence.id)).scalars())
        return ids[nth]
    finally:
        db.close()


def hyp(case_id: int, nth: int = 0) -> int:
    db = SessionLocal()
    try:
        ids = list(db.execute(select(Hypothesis.id).where(Hypothesis.case_id == case_id)
                              .order_by(Hypothesis.id)).scalars())
        return ids[nth]
    finally:
        db.close()


# =========================================================================== Scenario 1
SCENARIO_1_MESSAGE = ("The collection dashboard is showing incorrect numbers. For 10 Dec it says ₹1,07,106 "
                      "collected, but Finance's ledger says ₹81,506 for the same day.")

DASHBOARD_FIX_SEARCH = '''        WHERE date(paid_at) = ?
        """,
        (day.isoformat(),),
    ).fetchall()

    collected = round(sum(r["amount"] for r in rows), 2)'''
DASHBOARD_FIX_REPLACE = '''        WHERE date(datetime(paid_at, '+5 hours', '+30 minutes')) = ?
        """,
        (day.isoformat(),),
    ).fetchall()

    success = [r for r in rows if r["status"] == "success"]
    collected = round(sum(r["amount"] for r in success), 2)'''
DASHBOARD_TEST_SEARCH = '''    board = dashboard.leaderboard(conn, date(2026, 12, 10))
    assert [r["agent"] for r in board] == ["Bhavna Pawar", "Amit Kale"]
'''
DASHBOARD_TEST_REPLACE = DASHBOARD_TEST_SEARCH + '''

def test_summary_follows_ledger_rules(conn):
    """Regression: collected excludes reversals and days are IST calendar days, like the Finance ledger."""
    _pay(conn, 1, 1000, "2026-12-09 19:00:00")  # 00:30 IST on 10 Dec
    _pay(conn, 2, 2500, "2026-12-10 09:30:00")
    _pay(conn, 3, 700, "2026-12-10 10:00:00", status="reversed")
    _pay(conn, 4, 400, "2026-12-10 19:00:00")  # 00:30 IST on 11 Dec
    s = dashboard.daily_summary(conn, date(2026, 12, 10))
    assert s["collected_amount"] == 3500
    assert s["reversals"] == 700
    assert s["payments_count"] == 2
'''

GAP_SQL = """SELECT
  ROUND(SUM(CASE WHEN date(paid_at) = '2026-12-10' THEN amount END), 2) AS dashboard_basis_utc_all,
  ROUND(SUM(CASE WHEN status = 'success' AND date(datetime(paid_at, '+5 hours', '+30 minutes')) = '2026-12-10'
                 THEN amount END), 2) AS ledger_basis_ist_success,
  ROUND(SUM(CASE WHEN status = 'reversed' AND date(paid_at) = '2026-12-10' THEN amount END), 2) AS reversed_in_window,
  ROUND(SUM(CASE WHEN status = 'success' AND date(paid_at) = '2026-12-10'
                 AND date(datetime(paid_at, '+5 hours', '+30 minutes')) = '2026-12-11' THEN amount END), 2)
                 AS next_ist_day_counted,
  ROUND(SUM(CASE WHEN status = 'success' AND date(paid_at) = '2026-12-09'
                 AND date(datetime(paid_at, '+5 hours', '+30 minutes')) = '2026-12-10' THEN amount END), 2)
                 AS early_ist_missed
FROM payments"""


def scenario_1(case_id: int) -> list[Item]:
    c = case_id
    return [
        turn(call("search_knowledge", "Find the official definition of collected amount before asking anything.",
                  query="dashboard collected amount definition ledger", kinds=["business_rule"]),
             call("record_fact", "The requester gave both numbers.", key="observed_value",
                  value="Dashboard: ₹1,07,106 collected on 10 Dec", confidence=0.95, source_type="message"),
             call("record_fact", key="expected_value", value="Finance ledger: ₹81,506 for 10 Dec (source of truth)",
                  confidence=0.95, source_type="message"),
             call("set_classification", "Two systems disagree for one closed day, which the metric glossary says "
                  "must match to the rupee.", label="bug", confidence=0.8, alt_label="config",
                  rationale="The dashboard and the Finance ledger disagree for the same closed day (10 Dec). The "
                            "metric glossary says they must match to the rupee, so the dashboard is not behaving as "
                            "designed.",
                  sufficiency="Known: the screen, the date, both values and the source of truth. Unknown: the "
                              "cause. That is enough to investigate without more questions.")),
        turn(call("call_api_readonly", "Reproduce what Priya sees.", path="/api/dashboard/summary?date=2026-12-10"),
             call("call_api_readonly", "Compare with the source of truth.", path="/api/ledger/daily?date=2026-12-10")),
        lambda: turn(
            call("get_business_rule", "Confirm how collected amount must be computed.",
                 topic="dashboard collected amount reversals IST day"),
            call("add_hypothesis", "Reversals inflate the total.", rank=1,
                 statement="The dashboard counts reversed (bounced) payments in collected amount.",
                 test_plan="Sum reversed payments for the day and compare with the gap.",
                 evidence_for=[ev(c, "call_api_readonly", 0)]),
            call("add_hypothesis", "Day boundaries could differ.", rank=2,
                 statement="The dashboard groups payments by UTC date instead of the IST calendar day.",
                 test_plan="Count payments between 00:00 and 05:30 IST on either side of the day.")),
        turn(call("query_db_readonly", "Decompose the gap by status and day boundary.", sql=GAP_SQL,
                  purpose="split the dashboard/ledger gap into reversals and UTC-vs-IST day shifts"),
             call("read_file", "See how the dashboard computes the total.", path="collectx/dashboard.py")),
        lambda: turn(
            call("update_hypothesis", "The SQL and the code both show reversals are summed.",
                 hypothesis_id=hyp(c, 0), status="confirmed",
                 add_evidence_for=[ev(c, "query_db_readonly"), ev(c, "read_file"), ev(c, "get_business_rule")],
                 notes="daily_summary sums every row (no status filter); the reversed amount in the window is part "
                       "of the gap."),
            call("update_hypothesis", "The SQL shows the day-boundary shift too.", hypothesis_id=hyp(c, 1),
                 status="confirmed", add_evidence_for=[ev(c, "query_db_readonly"), ev(c, "read_file")],
                 notes="WHERE date(paid_at) uses the UTC date; payments between 00:00 and 05:30 IST land on the "
                       "previous day."),
            call("update_summary", summary="Dashboard collected amount for 10 Dec (₹1,07,106) does not match the "
                 "Finance ledger (₹81,506). Root cause confirmed: dashboard.daily_summary sums reversed payments and "
                 "buckets by UTC date instead of the IST day. Next: minimal fix in collectx/dashboard.py with a "
                 "regression test, then a PR.", title="Dashboard collected amount doesn't match the Finance ledger")),
        lambda: turn(call(
            "conclude_investigation", "Both confirmed causes explain the gap; this is a code defect.",
            outcome="fix_code", hypothesis_id=hyp(c, 0),
            root_cause="collectx/dashboard.py daily_summary sums every payment, including reversed ones, and groups "
                       "by the UTC date of paid_at instead of the IST calendar day the Finance ledger uses.",
            message="Found it. The dashboard adds up **every** payment for the day, including bounced ones that were "
                    "reversed, and it uses the UTC date, so payments made between midnight and 5:30 AM IST land on "
                    "the wrong day. The Finance ledger does neither, which is why the numbers differ. I'm preparing "
                    "a fix with a test now.",
            next_steps=["Exclude reversed payments from collected amount", "Bucket payments by IST calendar day",
                        "Add a regression test", "Open a PR for engineering review"])),
        lambda: turn(call(
            "propose_fix", "Smallest change that applies the glossary rules, with a regression test.",
            hypothesis_id=hyp(c, 0),
            summary="Count only successful payments in collected amount and bucket by the IST day; regression test.",
            edits=[
                {"path": "collectx/dashboard.py", "search": DASHBOARD_FIX_SEARCH, "replace": DASHBOARD_FIX_REPLACE},
                {"path": "collectx/dashboard.py", "search": '"payments_count": len(rows),',
                 "replace": '"payments_count": len(success),'},
                {"path": "collectx/dashboard.py", "search": "WHERE date(p.paid_at) = ? AND p.status = 'success'",
                 "replace": "WHERE date(datetime(p.paid_at, '+5 hours', '+30 minutes')) = ? "
                            "AND p.status = 'success'"},
                {"path": "tests/test_dashboard.py", "search": DASHBOARD_TEST_SEARCH,
                 "replace": DASHBOARD_TEST_REPLACE},
            ])),
        turn(call("run_tests", "Verify the fix and the existing rules.")),
        turn(call("open_pr", "Tests pass; hand it to engineering for review.",
                  title="Fix dashboard collected amount: exclude reversals, use IST day",
                  description="The collection dashboard disagreed with the Finance ledger for 10 Dec (₹1,07,106 vs "
                              "₹81,506). `daily_summary` summed reversed payments and grouped by the UTC date. This "
                              "change counts only successful payments and buckets by the IST calendar day (the "
                              "leaderboard too), matching the metric glossary. Adds a regression test.")),
        {"text": "The fix is ready for review. Once it's merged, the dashboard will match the ledger for 10 Dec "
                 "(₹81,506). I'll ask you to check it then."},
    ]


# =========================================================================== Scenario 3
SCENARIO_3_MESSAGE = ("Agents can't call customers after 7 PM, the dialer is broken. We are losing evening "
                      "promise-to-pays. Please fix it urgently.")


def scenario_3(case_id: int) -> list[Item]:
    c = case_id
    return [
        turn(call("record_fact", "The symptom is specific.", key="observed_behaviour",
                  value="Dialer blocks calls after 19:00", confidence=0.9, source_type="message"),
             call("record_fact", key="business_impact", value="Evening promise-to-pays lost", confidence=0.8,
                  source_type="message"),
             call("set_classification", "Reported as broken; a rule could also explain it, so investigate.",
                  label="bug", confidence=0.55, alt_label="config",
                  rationale="The requester reports the dialer refusing calls after 7 PM, which they see as a defect. "
                            "A calling-hours rule could also explain it, so confidence is low until checked.",
                  sufficiency="Known: what is blocked and when. Unknown: whether the block is intended. Logs, "
                              "config and rules can answer that without asking.")),
        turn(call("query_logs", "See what the dialer logs when it blocks a call.", module="dialer",
                  event="call.blocked", group_by="code", limit=5),
             call("call_api_readonly", "Reproduce one evening call.",
                  path="/api/dialer/can-call?at=2026-12-10T19:15:00%2B05:30")),
        turn(call("get_config", "The log cites calling_hours.yaml.", file="calling_hours.yaml"),
             call("get_config_history", "Who set the window and why.", file="calling_hours.yaml"),
             call("get_business_rule", "Check the governing rule.", topic="calling hours for recovery calls")),
        lambda: turn(
            call("add_hypothesis", "Config, history and rule all point the same way.", rank=1,
                 statement="The 19:00 cut-off is the intended RBI calling window, configured by Compliance; the "
                           "dialer is working as designed.",
                 evidence_for=[ev(c, "get_config"), ev(c, "get_config_history"), ev(c, "get_business_rule")]),
            call("add_hypothesis", "Rule out a timezone bug.", rank=2,
                 statement="The dialer misreads the timezone and closes the window too early.",
                 test_plan="Check that blocks start exactly at 19:00 IST.")),
        lambda: turn(
            call("update_hypothesis", hypothesis_id=hyp(c, 0), status="confirmed",
                 add_evidence_for=[ev(c, "query_logs")],
                 notes="Every block is CALL_WINDOW_CLOSED at or after 19:00 IST, citing calling_hours.yaml."),
            call("update_hypothesis", hypothesis_id=hyp(c, 1), status="rejected",
                 add_evidence_against=[ev(c, "call_api_readonly"), ev(c, "query_logs")],
                 notes="19:15 IST is blocked and 18:xx calls go through; the timezone is applied correctly."),
            call("set_classification", "The evidence shows intended behaviour, not a defect.", label="config",
                 confidence=0.95, trigger="evidence", alt_label="bug",
                 evidence_ids=[ev(c, "get_config"), ev(c, "get_config_history"), ev(c, "get_business_rule")],
                 rationale="Calls after 19:00 IST are blocked on purpose: calling_hours.yaml sets 08:00-19:00, "
                           "Compliance set it on 12 Aug 2022 (approval COMP-2022-031) to follow the RBI rule on "
                           "recovery agents. The code does what the config says.",
                 sufficiency="Config, its change history, the regulation and the logs agree. No code change is "
                             "needed; only Compliance can grant exceptions.")),
        lambda: turn(call(
            "conclude_investigation", "Explain the rule and the legitimate path, no code change.",
            outcome="no_code_change", hypothesis_id=hyp(c, 0),
            root_cause="The dialer blocks calls after 19:00 IST by design: config/calling_hours.yaml (08:00-19:00), "
                       "set by Compliance on 12 Aug 2022 under the RBI recovery-agent rule.",
            message="The dialer isn't broken: it blocks calls after **7 PM IST on purpose**. RBI rules for recovery "
                    "agents forbid calls before 8 AM or after 7 PM, and Compliance set this window in the dialer "
                    "config on 12 Aug 2022 (approval COMP-2022-031). Changing it in code would put us in breach, so "
                    "I've reclassified this from a bug to a configuration/compliance matter.\n\n"
                    "If a borrower **asks** to be called later, Compliance can approve an exception for that account. "
                    "To recover evening promise-to-pays, scheduling more call-backs between 5 and 7 PM, or a "
                    "WhatsApp reminder, are options within the rule.",
            next_steps=["No code change", "Exceptions: written request to Compliance (Arjun Mehta)",
                        "Optional: product request for evening call-back scheduling"])),
    ]


# =========================================================================== Scenario 5
SCENARIO_5_MESSAGE = ("The EMI schedule doesn't add up. A ₹1,000 loan split into 3 instalments shows ₹333.33 x 3 = "
                      "₹999.99, so every such loan is short by a paisa in our books.")

EMI_SEARCH = "    each = round(total / n, 2)\n    return [each] * n\n"
EMI_ROUND_UP = ("    each = math.ceil(total / n * 100) / 100  # round up so the schedule is never short\n"
                "    return [each] * n\n")
EMI_REMAINDER = ("    each = round(total / n, 2)\n"
                 "    last = round(total - each * (n - 1), 2)  # the remainder goes on the last instalment\n"
                 "    return [each] * (n - 1) + [last]\n")
EMI_TEST_SEARCH = ("    applied = emi.allocate_payment(450.5, [333.33, 333.33, 333.34])\n"
                   "    assert round(sum(applied), 2) == 450.5\n")
EMI_TEST_REPLACE = EMI_TEST_SEARCH + '''

@pytest.mark.parametrize("total,n", [(1000, 3), (100, 3), (50, 7), (12345.67, 12)])
def test_schedule_adds_up_to_total(total, n):
    """Regression: instalments add up to the amount owed, to the paisa, and stay (almost) equal."""
    parts = emi.split_amount(total, n)
    assert round(sum(parts), 2) == total
    assert max(parts) - min(parts) < 0.1
'''


def _emi_attempt(c: int, summary: str, body: str, *, add_import: bool) -> Callable[[], dict[str, Any]]:
    edits = [{"path": "collectx/emi.py", "search": EMI_SEARCH, "replace": body},
             {"path": "tests/test_emi.py", "search": EMI_TEST_SEARCH, "replace": EMI_TEST_REPLACE}]
    if add_import:
        edits.insert(0, {"path": "collectx/emi.py", "search": "from __future__ import annotations\n",
                         "replace": "from __future__ import annotations\n\nimport math\n"})
    return lambda: turn(call("propose_fix", hypothesis_id=hyp(c, 0), summary=summary, edits=edits))


def scenario_5(case_id: int, *, forced_failure: bool = False) -> list[Item]:
    c = case_id
    head: list[Item] = [
        turn(call("set_classification", "Clear, reproducible arithmetic defect with an example.", label="bug",
                  confidence=0.85,
                  rationale="split_amount(1000, 3) returns instalments that sum to 999.99, not 1000: the schedule "
                            "does not add up to the loan amount.",
                  sufficiency="The example is concrete and reproducible; nothing else is needed to investigate.")),
        turn(call("call_api_readonly", "Reproduce the example.", path="/api/emi/schedule?total=1000&n=3"),
             call("read_file", "See how the split is computed.", path="collectx/emi.py"),
             call("read_file", "See which rules the tests encode.", path="tests/test_emi.py")),
        lambda: turn(
            call("add_hypothesis", rank=1, statement="split_amount rounds every instalment to paise and drops the "
                 "rounding remainder, so the total is short.",
                 evidence_for=[ev(c, "call_api_readonly"), ev(c, "read_file", 0)])),
        lambda: turn(
            call("update_hypothesis", hypothesis_id=hyp(c, 0), status="confirmed",
                 add_evidence_for=[ev(c, "read_file", 0)],
                 notes="each = round(total / n, 2); [each] * n loses 0.01 for 1000/3."),
            call("conclude_investigation", outcome="fix_code", hypothesis_id=hyp(c, 0),
                 root_cause="collectx/emi.py split_amount rounds each instalment to paise and returns [each] * n, "
                            "dropping the rounding remainder (₹0.01 for ₹1,000 / 3).",
                 message="Confirmed: the schedule rounds every instalment to the paisa and throws away the leftover, "
                         "so ₹1,000 / 3 becomes 3 x ₹333.33. I'm fixing it so the instalments always add up to the "
                         "loan amount.")),
        _emi_attempt(c, "Round each instalment up so the schedule is never short.", EMI_ROUND_UP, add_import=True),
        turn(call("run_tests", "Check the obvious fix against the ledger rules.")),
    ]
    if forced_failure:
        return head + [
            _emi_attempt(c, "Keep equal rounded instalments and put the remainder on the last one.", EMI_REMAINDER,
                         add_import=False),
            turn(call("run_tests")),
            _emi_attempt(c, "Same remainder-on-last approach, retried.", EMI_REMAINDER, add_import=False),
            turn(call("run_tests")),
        ]
    return head + [
        lambda: turn(call("update_hypothesis", hypothesis_id=hyp(c, 0), status="confirmed",
                          notes="Rounding up overcharges (3 x 333.34 = 1000.02) and breaks "
                                "test_schedule_never_overcharges: the borrower may never be asked for more than "
                                "they owe. Keep equal instalments and put the remainder on the last one."),
                     call("propose_fix", hypothesis_id=hyp(c, 0),
                          summary="Keep equal rounded instalments and put the remainder on the last one.",
                          edits=[{"path": "collectx/emi.py", "search": EMI_SEARCH, "replace": EMI_REMAINDER},
                                 {"path": "tests/test_emi.py", "search": EMI_TEST_SEARCH,
                                  "replace": EMI_TEST_REPLACE}])),
        turn(call("run_tests")),
        turn(call("open_pr", title="Fix EMI schedule: instalments add up to the loan amount",
                  description="`split_amount(1000, 3)` returned 3 x 333.33 = 999.99. The first attempt (round each "
                              "instalment up) overcharged the borrower (1000.02) and failed "
                              "`test_schedule_never_overcharges`. This change keeps equal rounded instalments and "
                              "puts the remainder on the last one (333.33, 333.33, 333.34). Adds a regression test.")),
        {"text": "Fixed in a PR: ₹1,000 over 3 instalments is now ₹333.33, ₹333.33 and ₹333.34. My first idea "
                 "(rounding up) would have overcharged borrowers, and the tests caught it, so I changed approach."},
    ]


SCENARIOS = {
    "dashboard": (SCENARIO_1_MESSAGE, "priya@credresolve.dev", scenario_1),
    "calling_hours": (SCENARIO_3_MESSAGE, "priya@credresolve.dev", scenario_3),
    "emi": (SCENARIO_5_MESSAGE, "rahul@credresolve.dev", scenario_5),
}
