"""Scripted Scenarios 2 and 4: product requirement management without a Gemini key.

Same idea as ``scripted.py``: the real agent loop, policy engine, tools and rules run;
only the model's decisions are pre-written. The people's turns (replies, a PM
resolving conflicts, an approver signing off) go through the same code the API uses.
Used by tests and by ``python -m app.demo.replay productivity conflict`` for screenshots.
Never used for evaluation results.

Scenario 2: "We need AI to improve agent productivity." -> problem first (time study from the
knowledge base), alternatives (non-AI first), only stated choices become agreed decisions,
PRD v1 draft -> v2 -> approval -> tickets.

Scenario 4: on CR-1004 (approved PRD: daily CSV for Finance), Priya (Ops) asks for hourly Excel
files. The agent raises two conflicts and keeps the agreed decisions in force; the PM resolves
them (one combined decision, one kept); the agent writes PRD v3, gets it approved, adds a ticket.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sqlalchemy import select

from ..agent import product
from ..agent.dispatch import run_sync
from ..core import audit
from ..db import SessionLocal
from ..llm.fake import FakeProvider
from ..llm.router import LLMRouter, set_router
from ..models import Approval, Case, Conflict, KnowledgeItem, Message, Ticket, User
from .scripted import Item, Steps, call, turn


# --------------------------------------------------------------------------- helpers
def _db():
    return SessionLocal()


def last_user_message(case_id: int, email: str | None = None) -> int:
    db = _db()
    try:
        q = select(Message).where(Message.case_id == case_id, Message.author_type == "user")
        if email:
            uid = db.execute(select(User.id).where(User.email == email)).scalar_one()
            q = q.where(Message.author_id == uid)
        return db.execute(q.order_by(Message.id.desc()).limit(1)).scalar_one().id
    finally:
        db.close()


def knowledge_id(title_part: str) -> int:
    db = _db()
    try:
        return db.execute(select(KnowledgeItem.id).where(KnowledgeItem.title.contains(title_part))).scalars().first()
    finally:
        db.close()


def ticket_key(case_id: int, nth: int) -> str:
    db = _db()
    try:
        return list(db.execute(select(Ticket.key).where(Ticket.case_id == case_id).order_by(Ticket.id)).scalars())[nth]
    finally:
        db.close()


def play(case_id: int, items: list[Item], trigger: str = "message") -> None:
    set_router(LLMRouter(FakeProvider(script=Steps(items))))
    try:
        run_sync(case_id, trigger)
    finally:
        set_router(None)


def say(case_id: int, email: str, text: str) -> int:
    db = _db()
    try:
        user = db.execute(select(User).where(User.email == email)).scalar_one()
        m = Message(case_id=case_id, author_type="user", author_id=user.id, content=text)
        db.add(m)
        audit.record(db, action="message.user", actor_type="user", actor_id=user.id, case_id=case_id,
                     payload={"chars": len(text), "scripted": True})
        db.commit()
        return m.id
    finally:
        db.close()


def approve_pending(case_id: int, email: str, reason: str) -> None:
    db = _db()
    try:
        user = db.execute(select(User).where(User.email == email)).scalar_one()
        appr = db.execute(select(Approval).where(Approval.case_id == case_id, Approval.status == "pending")
                          .order_by(Approval.id.desc())).scalars().first()
        product.decide_approval(db, appr, user, approve=True, reason=reason)
        db.commit()
    finally:
        db.close()


def resolve(case_id: int, topic: str, email: str, outcome: str, rationale: str, statement: str = "") -> None:
    db = _db()
    try:
        user = db.execute(select(User).where(User.email == email)).scalar_one()
        c = db.execute(select(Conflict).where(Conflict.case_id == case_id, Conflict.topic == topic,
                                              Conflict.status == "open")).scalar_one()
        product.resolve_conflict(db, c, user, outcome=outcome, rationale=rationale, statement=statement)
        db.commit()
    finally:
        db.close()


Lazy = Callable[[], dict[str, Any]]


# =========================================================================== Scenario 2
SCENARIO_2_MESSAGE = "We need AI to improve agent productivity."
SCENARIO_2_REPLY_1 = ("After-call work is the big one. Agents type notes and pick a disposition after every call. I "
                      "want connected calls per agent per day up: the bottom half is around 34 and I'd like everyone "
                      "near 45. It's for all 300 agents in Pune and Jaipur.")
SCENARIO_2_REPLY_2 = ("Let's do the no-AI option for everyone first, then pilot the AI notes in Pune with 20 agents. "
                      "Calls are recorded with consent. Target: bottom-half agents at 45 connected calls a day within "
                      "two months.")

DISPOSITION_SQL = ("SELECT disposition, COUNT(*) AS connected_calls FROM call_attempts WHERE result = 'connected' "
                   "GROUP BY disposition ORDER BY connected_calls DESC")


def scenario_2_run_1(c: int) -> list[Item]:
    return [
        turn(call("search_knowledge", "Find what is already known about agent productivity before asking.",
                  query="agent productivity time study after-call work"),
             call("find_similar_cases", "Check for an earlier request like this.", query="agent productivity AI")),
        lambda: turn(
            call("record_fact", "The ask names a solution (AI), not a problem.", key="request_as_stated",
                 value="Use AI to improve agent productivity (no problem, metric or users stated yet)",
                 confidence=0.95, source_type="message", source_ref=str(last_user_message(c))),
            call("record_fact", "The time study gives a baseline without asking.", key="time_study_baseline",
                 value="After-call work is 14 min per productive hour; top-quartile agents make 52 connected "
                       "calls/day vs 34 for the bottom quartile, mostly due to after-call work; no agreed "
                       "productivity KPI", confidence=0.8, source_type="knowledge",
                 source_ref=str(knowledge_id("time study"))),
            call("ask_user", "Find the problem and the number that should move before discussing AI.",
                 preamble="Before we talk about AI, I want to pin down the problem. The Ops time study (Sep 2026) "
                          "shows agents spend about **14 minutes of every productive hour** on after-call work, and "
                          "top-quartile agents make 52 connected calls a day against 34 for the bottom quartile, "
                          "mostly because of that. There's no agreed productivity target yet.",
                 questions=[
                     {"text": "Which part of an agent's day do you most want to change?",
                      "fact_key": "underlying_problem",
                      "options": ["After-call notes and dispositions", "Waiting for the dialer",
                                  "Looking up account history", "Something else"]},
                     {"text": "Which number should move, and to what? For example connected calls per agent per "
                              "day, from about 34 to ...", "fact_key": "success_metric",
                      "options": ["Connected calls per day", "PTP kept rate", "Amount collected per agent"]},
                 ])),
    ]


SCENARIO_2_ALTERNATIVES = [
    {"option": "One-tap disposition picker (top codes first) and note templates per disposition; no AI",
     "tradeoffs": "Cheapest and fastest; uses the disposition codes we already record; helps every agent from "
                  "day one; does not remove free-text notes for complex calls.", "recommended": True},
    {"option": "AI drafts the call note and suggests the next follow-up from the recording; agent confirms",
     "tradeoffs": "Bigger time saving on complex calls; needs recordings with consent, a Compliance review and "
                  "model cost per call; quality must be checked before scaling."},
    {"option": "Coaching the bottom half on after-call habits (no product change)",
     "tradeoffs": "No build cost; slower and harder to sustain; the time study shows the gap is mostly tooling."},
]


def scenario_2_run_2(c: int) -> list[Item]:
    return [
        lambda: turn(
            call("record_fact", "Priya named the problem.", key="underlying_problem",
                 value="After-call work: agents type free-text notes and pick a disposition after every call",
                 confidence=0.9, source_type="message", source_ref=str(last_user_message(c))),
            call("record_fact", key="success_metric", value="Connected calls per agent per day: bottom half ~34, "
                 "target ~45", confidence=0.85, source_type="message", source_ref=str(last_user_message(c))),
            call("record_fact", key="affected_users", value="All ~300 tele-calling agents in Pune and Jaipur "
                 "(as stated by Ops)", confidence=0.85, source_type="message", source_ref=str(last_user_message(c))),
            call("set_classification", "A capability to cut after-call work does not exist yet.", label="feature",
                 confidence=0.8, alt_label="enhancement",
                 rationale="The problem is after-call work (notes and dispositions) and there is no tool that "
                           "reduces it today. Parts of it (the disposition screen) exist, so some options are "
                           "enhancements, but the request as a whole is a new capability.",
                 sufficiency="Known: the problem, the affected agents, a baseline and a target. Unknown: which "
                             "solution, constraints for AI on call recordings. Enough to shape a PRD.")),
        turn(call("query_db_readonly", "Check what the system already records after a call.", sql=DISPOSITION_SQL,
                  purpose="disposition codes used on connected calls")),
        turn(call("propose_decision", "Option A, my suggestion; not agreed by anyone yet.", topic="solution.no_ai",
                  statement="One-tap disposition picker (top codes first) and note templates per disposition.",
                  rationale="Uses existing disposition codes; fastest path to less after-call work."),
             call("propose_decision", "Option B, also only a suggestion.", topic="solution.ai_assist",
                  statement="AI drafts the call note and suggests the next follow-up; the agent confirms or edits.",
                  rationale="Larger saving on complex calls; needs recordings and a Compliance review."),
             call("update_prd", "Write down the problem framing and options so far.",
                  title="Reduce after-call work for tele-calling agents",
                  change_summary="First draft: problem, users, baseline and options. Nothing agreed yet.",
                  problem="Agents spend about 14 minutes of every productive hour on after-call work (typing notes, "
                          "picking a disposition, scheduling a promise-to-pay). Bottom-half agents make ~34 "
                          "connected calls a day against 52 for the top quartile, mostly because of this.",
                  affected_users="All ~300 tele-calling agents in Pune and Jaipur, and their team leads.",
                  current_workaround="Free-text notes (40% under five words) and a 27-code disposition list "
                                     "where three codes cover 70% of calls.",
                  impact="If bottom-half agents reached 45 connected calls a day, that is ~11 more connected calls "
                         "per agent per day across ~150 agents.",
                  success_metrics=["Connected calls per agent per day, bottom half: from ~34 to 45 (target to "
                                   "confirm)."],
                  alternatives=SCENARIO_2_ALTERNATIVES,
                  existing_capabilities=["Disposition codes are already recorded per call (call_attempts."
                                         "disposition: PTP, paid_already, wrong_number, callback, refused).",
                                         "Ops time-and-motion study, Sep 2026 (baseline for after-call work)."],
                  open_questions=["Which option (or sequence) to take forward?",
                                  "Are calls recorded with customer consent (needed for AI drafting)?",
                                  "Target and deadline for the metric?"])),
        turn(call("ask_user", "The choice between options and the AI constraint are theirs to make.",
                 preamble="I've drafted a first PRD. Three ways to cut after-call work, cheapest first:\n\n"
                          "1. **One-tap dispositions and note templates** (no AI): fastest, helps everyone.\n"
                          "2. **AI drafts the note** and suggests the next step from the recording; the agent "
                          "confirms. Bigger saving, but needs recordings with consent and a Compliance review.\n"
                          "3. **Coaching** the bottom half (no build).\n\nI'd start with 1 and pilot 2.",
                 questions=[
                     {"text": "Which should we take forward?", "fact_key": "solution_choice",
                      "options": ["1 for everyone", "1, then pilot 2", "2 straight away", "3 only"]},
                     {"text": "Are calls recorded today with customer consent? AI drafting needs the recording.",
                      "fact_key": "call_recording_consent", "options": ["Yes, with consent", "Only some calls",
                                                                        "Not sure"]},
                 ])),
    ]


def scenario_2_run_3(c: int) -> list[Item]:
    def agreed(topic: str, statement: str, why: str) -> Lazy:
        return lambda: call("propose_decision", why, topic=topic, statement=statement, status="agreed",
                            source_message_id=last_user_message(c), rationale="Chosen by Priya (Ops).")

    return [
        lambda: turn(
            agreed("solution.no_ai", "Phase 1: one-tap disposition picker and note templates for all agents.",
                   "Priya chose option 1 for everyone.")(),
            agreed("solution.ai_assist", "Phase 2: AI-drafted call notes piloted with 20 agents in Pune; the agent "
                   "confirms or edits every draft.", "Priya chose to pilot option 2 in Pune.")(),
            agreed("success.metric", "Bottom-half agents reach 45 connected calls per day (from ~34) within two "
                   "months of Phase 1 launch.", "Priya set the target and deadline.")(),
            call("propose_decision", "Likely needed in Pune, but nobody asked for it: keep it proposed.",
                 topic="ai.languages", statement="AI drafts work for Hindi and Marathi calls as well as English.",
                 rationale="Most Pune calls are not in English; to confirm with Ops."),
            call("record_fact", key="call_recording_consent", value="Calls are recorded with customer consent",
                 confidence=0.9, source_type="message", source_ref=str(last_user_message(c)))),
        turn(call("update_prd", "Rebuild the PRD from what was agreed.",
                  change_summary="Priya chose a phased plan and the target. Added acceptance criteria, edge cases "
                                 "and dependencies.",
                  success_metrics=["Connected calls per agent per day, bottom half: from ~34 to 45 within two months "
                                   "of Phase 1 launch (dialer report, weekly).",
                                   "After-call work per productive hour: from 14 min to under 8 min (repeat time "
                                   "study)."],
                  acceptance_criteria=[
                      "After a connected call, the disposition picker shows the five most used codes first and "
                      "saves with one tap.",
                      "Choosing a disposition offers a note template the agent can edit; notes stay optional.",
                      "Pilot agents get an AI-drafted note within 5 seconds of the call ending; nothing is saved "
                      "until the agent confirms or edits it.",
                      "Ops can see connected calls per agent per day for pilot and non-pilot agents.",
                  ],
                  edge_cases=["Dropped or very short calls: no AI draft, disposition only.",
                              "Agent rejects the AI draft: the edit is kept as feedback to improve drafts.",
                              "Calls where the customer withdrew recording consent: no AI draft."],
                  dependencies=["Compliance review of AI use of call recordings (before Phase 2).",
                                "Dialer vendor API to save dispositions from the new picker."],
                  open_questions=["Do AI drafts need Hindi and Marathi from day one (proposed, not confirmed)?",
                                  "Retention period for AI drafts that agents reject?"],
                  out_of_scope=["Auto-saving notes without agent confirmation.", "Automated or AI-led calls."])),
        turn(call("request_approval", "Agreed scope, metric and acceptance criteria are in place; no conflicts.",
                  summary="PRD v2 for **reducing after-call work** is ready for sign-off. Phase 1: one-tap "
                          "dispositions and note templates for all agents. Phase 2: AI-drafted notes piloted with 20 "
                          "agents in Pune, always confirmed by the agent. Target: bottom-half agents from ~34 to 45 "
                          "connected calls a day within two months. Open: language support for AI drafts and a "
                          "Compliance review before Phase 2.")),
    ]


def scenario_2_run_4(c: int) -> list[Item]:
    return [
        turn(call("create_ticket", "Phase 1 first: everything else builds on it.",
                  title="One-tap disposition picker with most-used codes first",
                  description="Phase 1 (solution.no_ai). After a connected call, show the five most used "
                              "disposition codes first and save with one tap through the dialer API.",
                  acceptance_criteria=["Top five codes shown first, ordered by usage over the last 30 days",
                                       "One tap saves the disposition through the dialer API",
                                       "Full code list still reachable in one step"])),
        lambda: turn(
            call("create_ticket", title="Note templates per disposition",
                 description="Phase 1 (solution.no_ai). Offer an editable note template when a disposition is "
                             "chosen; notes stay optional.",
                 acceptance_criteria=["Each of the top five codes has a template", "Agent can edit before saving"],
                 depends_on=[ticket_key(c, 0)]),
            call("create_ticket", title="AI-drafted call notes pilot for 20 Pune agents",
                 description="Phase 2 (solution.ai_assist). Draft the note and the next follow-up from the "
                             "recording; the agent confirms or edits. Starts after the Compliance review.",
                 acceptance_criteria=["Draft within 5 s of call end for pilot agents",
                                      "Nothing saved until the agent confirms or edits",
                                      "No draft when recording consent is missing",
                                      "Pilot vs non-pilot connected calls per day visible to Ops"],
                 depends_on=[ticket_key(c, 0)])),
        {"text": "Meera approved the PRD, so I've opened three tickets: the one-tap disposition picker first, then "
                 "note templates and the 20-agent AI pilot in Pune, which both build on it. The pilot also waits "
                 "for a Compliance review of AI use of call recordings. I'll track them and report progress against "
                 "the 45-calls-a-day target."},
    ]


def run_scenario_2(open_case: Callable[[str, str], int]) -> int:
    c = open_case(SCENARIO_2_MESSAGE, "priya@credresolve.dev")
    play(c, scenario_2_run_1(c))
    say(c, "priya@credresolve.dev", SCENARIO_2_REPLY_1)
    play(c, scenario_2_run_2(c))
    say(c, "priya@credresolve.dev", SCENARIO_2_REPLY_2)
    play(c, scenario_2_run_3(c))
    approve_pending(c, "meera@credresolve.dev", "Good plan. Phase 2 only after Compliance signs off.")
    play(c, scenario_2_run_4(c), trigger="approval")
    return c


# =========================================================================== Scenario 4
SCENARIO_4_MESSAGE = ("Ops needs this report too, but once a day is too late for us. Please make it hourly during "
                      "working hours, as an Excel file with one sheet per centre, so my team leads can track the "
                      "day.")
SCENARIO_4_REPLY = ("Mostly to move agents between buckets when one is falling behind by early afternoon. Honestly a "
                    "live view by centre would do, we don't need a file.")


def scenario_4_run_1(c: int) -> list[Item]:
    def src() -> int:
        return last_user_message(c, "priya@credresolve.dev")

    return [
        lambda: turn(
            call("record_fact", "Ops's request, as stated.", key="ops_request",
                 value="Hourly report during working hours, Excel with one sheet per centre, for Ops team leads",
                 confidence=0.9, source_type="message", source_ref=str(src())),
            call("raise_conflict", "Hourly contradicts the agreed daily schedule; Finance and Meera agreed it.",
                 topic="export.frequency", new_statement="Hourly during working hours (09:00-19:00 IST).",
                 source_message_id=src(),
                 summary="**Conflict on export frequency.** Finance (Rahul) agreed a **daily** export at 07:00 IST "
                         "for the previous day, because it has to match the closed ledger, and Meera approved it in "
                         "PRD v1. Priya (Ops) now needs numbers **hourly** during the day. The agreed decision stays "
                         "in force until a PM or approver decides.",
                 suggestion="Keep the 07:00 daily CSV for Finance. Give Ops team leads an intraday view of "
                            "collections by centre in the dashboard, refreshed hourly, instead of a second export."),
            call("raise_conflict", "Excel contradicts the agreed CSV format.", topic="export.format",
                 new_statement="Excel workbook with one sheet per centre.", source_message_id=src(),
                 summary="**Conflict on export format.** The agreed format is **CSV**, which the Finance ledger "
                         "import accepts. Ops asks for an **Excel file with a sheet per centre**. CSV stays agreed "
                         "until a PM or approver decides.",
                 suggestion="Keep CSV for the ledger import; add the centre as a column, or cover the per-centre "
                            "breakdown in the intraday view.")),
        turn(call("update_prd", "Record the open conflicts in a new draft; agreed requirements do not change.",
                  change_summary="Ops's request recorded as two open conflicts. Agreed requirements unchanged; "
                                 "v1 stays in force.",
                  open_questions=["What do Ops team leads do with intraday numbers, and how often do they need "
                                  "them?"])),
        turn(call("ask_user", "The underlying need decides which way out works for both teams.",
                  preamble="Thanks Priya. Hourly Excel files contradict two decisions Finance agreed and Meera "
                           "approved (daily at 07:00, CSV), so I **haven't changed them**: PRD v1 stays in force and "
                           "ENG-101 carries on. I've raised both as conflicts for Ananya (PM) and Meera to decide, "
                           "and let Rahul know.",
                  questions=[{"text": "What will your team leads do with the hourly numbers? That helps find an "
                                      "option that works for both teams.", "fact_key": "ops_intraday_use",
                              "options": ["Move agents between buckets", "Report progress upwards",
                                          "Chase agents who are behind"]}])),
    ]


def scenario_4_run_2(c: int) -> list[Item]:
    return [
        lambda: turn(call("record_fact", "This is the need behind the hourly file.", key="ops_intraday_use",
                          value="Team leads rebalance agents between buckets when one falls behind by early "
                                "afternoon; a live view by centre is enough, no file needed", confidence=0.9,
                          source_type="message", source_ref=str(last_user_message(c, "priya@credresolve.dev")))),
        {"text": "That helps a lot: it means Ops's need can be met **without changing Finance's export**. A live "
                 "view by centre, refreshed hourly, fits better than a file for moving agents mid-day, and it's "
                 "what I suggested on both conflicts. Ananya or Meera will decide; until then the daily CSV stands."},
    ]


SCENARIO_4_COMBINED = ("Daily CSV at 07:00 IST for the previous IST day stays as Finance's export. Ops team leads "
                       "get an intraday collections view by centre in the dashboard, refreshed hourly; no hourly "
                       "file.")


def scenario_4_run_3(c: int) -> list[Item]:
    return [
        turn(call("update_prd", "Reflect Ananya's decisions; requirements changed, so this needs approval.",
                  change_summary="Conflicts resolved by Ananya: the daily CSV stays for Finance; Ops gets an hourly "
                                 "intraday view by centre. Requirements changed, so v3 needs approval.",
                  affected_users="Finance team (4 analysts); Ops managers and team leads in Pune and Jaipur.",
                  acceptance_criteria=[
                      "At 07:00 IST a CSV for the previous IST day is available to Finance and Ops managers.",
                      "The CSV total equals the Finance ledger total for that day, to the rupee.",
                      "Reversed payments are excluded; each row has payment id, account, agent, amount, mode, time "
                      "(IST) and centre.",
                      "Users outside Finance and Ops managers cannot download it.",
                      "Ops team leads see today's collections by centre in the dashboard, refreshed at least hourly.",
                  ],
                  out_of_scope=["Hourly or intraday file exports (Ops uses the intraday view).",
                                "Excel or PDF formats."],
                  open_questions=[])),
        turn(call("request_approval", "Requirements changed after the conflicts were resolved.",
                  summary="PRD v3 is ready for sign-off. What changed since the approved v1: the daily 07:00 CSV for "
                          "Finance is unchanged (format kept as CSV, now with a centre column), and Ops team leads "
                          "get an hourly-refreshed intraday view of collections by centre in the dashboard instead "
                          "of hourly files. Both conflicts were resolved by Ananya.")),
    ]


def scenario_4_run_4(c: int) -> list[Item]:
    return [
        turn(call("create_ticket", "The only new work in v3.", title="Intraday collections view by centre for Ops",
                  description="From PRD v3 (export.frequency, combined decision): show today's collections by centre "
                              "in the dashboard for Ops team leads, refreshed at least hourly. Finance's daily CSV "
                              "(ENG-101) is unchanged.",
                  acceptance_criteria=["Collections for the current IST day, per centre, refreshed at least hourly",
                                       "Same success-only, IST-day rules as the ledger",
                                       "Visible to Ops managers and team leads only"])),
        {"text": "Meera approved PRD v3. I've added one ticket for the intraday view by centre; Finance's daily "
                 "CSV work (ENG-101, ENG-102) continues unchanged. Priya, I'll let you know when the view is ready "
                 "to try."},
    ]


def run_scenario_4() -> int:
    db = _db()
    try:
        c = db.execute(select(Case).where(Case.key == "CR-1004")).scalar_one().id
    finally:
        db.close()
    say(c, "priya@credresolve.dev", SCENARIO_4_MESSAGE)
    play(c, scenario_4_run_1(c))
    say(c, "priya@credresolve.dev", SCENARIO_4_REPLY)
    play(c, scenario_4_run_2(c))
    resolve(c, "export.frequency", "ananya@credresolve.dev", "combine", statement=SCENARIO_4_COMBINED,
            rationale="Finance needs final numbers that match the ledger close; Ops needs to rebalance agents "
                      "mid-day, which a live view serves better than a file.")
    resolve(c, "export.format", "ananya@credresolve.dev", "keep_existing",
            rationale="The ledger import needs CSV, and Ops no longer needs a file.")
    play(c, scenario_4_run_3(c), trigger="conflict_resolved")
    approve_pending(c, "meera@credresolve.dev", "Good compromise: Finance keeps its close, Ops gets what it needs.")
    play(c, scenario_4_run_4(c), trigger="approval")
    return c
