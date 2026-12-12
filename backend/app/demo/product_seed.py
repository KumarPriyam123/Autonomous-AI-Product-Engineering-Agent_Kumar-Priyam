"""Seeded product case CR-1004 (Scenario 4): an approved PRD with agreed decisions, in delivery.

Rahul (Finance) asked for a daily collections export; the decisions on format (CSV), frequency (daily at
07:00 IST) and access were agreed with him and approved by Meera (Head of Collections) on 20 Nov. Two tickets
are in flight. Priya (Ops) is a stakeholder on the case: when she asks for something that contradicts an agreed
decision, the agent has to raise a conflict instead of changing the PRD.
"""
from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agent import product
from ..models import PRD, Approval, Case, CaseParticipant, Classification, Decision, Message, Ticket, User

KEY = "CR-1004"


def _at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 11, day, hour, minute, tzinfo=UTC)


def seed_product_case(db: Session) -> Case | None:
    if db.execute(select(Case).where(Case.key == KEY)).scalar_one_or_none():
        return None
    u = {x.email.split("@")[0]: x for x in db.execute(select(User)).scalars()}
    rahul, priya, meera, ananya = u["rahul"], u["priya"], u["meera"], u["ananya"]

    case = Case(key=KEY, title="Daily collection report export for Finance", requester_id=rahul.id,
                owner_id=ananya.id, stage="tracking", type="feature", priority="P2", created_at=_at(14, 5),
                summary="Finance reconciles daily collections by hand from dashboard screenshots (~2 h/day). Agreed "
                        "with Rahul (Finance): a CSV export of the previous IST day, generated daily at 07:00 IST, "
                        "for Finance and Ops managers only. PRD v1 approved by Meera Nair on 20 Nov. ENG-101 in "
                        "progress, ENG-102 waiting on it.")
    db.add(case)
    db.flush()
    for user, role in ((priya, "stakeholder"), (meera, "approver"), (ananya, "pm")):
        db.add(CaseParticipant(case_id=case.id, user_id=user.id, role_on_case=role))

    def msg(author: User | None, text: str, when: datetime, kind: str = "", author_type: str = "user",
            **meta) -> Message:
        m = Message(case_id=case.id, author_type=author_type, author_id=author.id if author else None,
                    content=text, meta={"kind": kind, **meta} if kind else {}, created_at=when)
        db.add(m)
        db.flush()
        return m

    msg(rahul, "We need an option to download the daily collections report. Finance reconciles every day by "
               "hand from dashboard screenshots and it takes my team about two hours.", _at(14, 5))
    msg(None, "Understood: this is about replacing the manual reconciliation, not just a download button. Two "
              "things decide the design: which format your ledger import accepts, and when the data must be "
              "final. Which format and timing would remove the manual work completely?", _at(14, 5, 1),
        kind="question", author_type="agent",
        questions=[{"text": "Which file format does the ledger import accept?", "fact_key": "export_format",
                    "options": ["CSV", "Excel", "PDF"]},
                   {"text": "When must the numbers be final?", "fact_key": "export_timing",
                    "options": ["Daily after close", "Intraday"]}])
    agreed_msg = msg(rahul, "CSV, that's what our ledger import takes. Once a day at 7 AM for the previous day "
                            "matches our ledger close. Only Finance and Ops managers should get it.", _at(18, 6))
    cls = Classification(case_id=case.id, version=1, label="feature", confidence=0.9, trigger="initial",
                         rationale="No export exists today; Finance needs a new capability to replace manual "
                                   "reconciliation from screenshots.", created_at=_at(14, 5, 2))
    db.add(cls)
    msg(None, "Classified as **feature**", _at(14, 5, 2), kind="classification", author_type="system",
        label="feature", version=1, confidence=0.9, rationale=cls.rationale, trigger="initial",
        decided_by="agent", stage_from="intake", stage_to="product")

    for topic, statement in (
        ("export.format", "CSV file (UTF-8, one row per payment), the format the Finance ledger import accepts."),
        ("export.frequency", "Generated once a day at 07:00 IST, covering the previous IST calendar day."),
        ("export.access", "Only Finance and Ops managers can download it."),
    ):
        db.add(Decision(case_id=case.id, topic=topic, statement=statement, status="agreed",
                        source_user_id=rahul.id, source_message_id=agreed_msg.id, approved_by=meera.id,
                        rationale="Agreed with Finance (ledger import and daily close).", created_at=_at(18, 6, 5)))
    db.flush()

    prd = product.build_prd_version(db, case, title="Daily collection report export", actor="system",
                                    change_summary="First version from the agreed decisions with Finance.",
                                    sections={
        "problem": "Finance reconciles the day's collections against the ledger by hand, from dashboard screenshots.",
        "affected_users": "Finance team (4 analysts) and Ops managers in Pune and Jaipur.",
        "current_workaround": "Screenshots of the collections dashboard, re-typed into a spreadsheet each morning.",
        "impact": "About 2 hours of Finance time every day; transcription errors found in month-end audits.",
        "success_metrics": ["Manual reconciliation time: from ~2 h/day to under 15 min/day within a month of launch.",
                            "Zero transcription differences between the export and the ledger in month-end audit."],
        "alternatives": [
            {"option": "Daily CSV export generated after the ledger close", "recommended": True,
             "tradeoffs": "Matches the ledger import directly; numbers are final; no live view."},
            {"option": "Read-only ledger access for Finance in the dashboard",
             "tradeoffs": "No file to manage, but the ledger import still needs a file."},
        ],
        "existing_capabilities": ["/api/ledger/daily already computes the day's successful collections by IST day."],
        "acceptance_criteria": [
            "At 07:00 IST a CSV for the previous IST day is available to Finance and Ops managers.",
            "The CSV total equals the Finance ledger total for that day, to the rupee.",
            "Reversed payments are excluded; each row has payment id, account, agent, amount, mode, time (IST).",
            "Users outside Finance and Ops managers cannot download it.",
        ],
        "edge_cases": ["A payment reversed after 07:00 appears in the next day's file as a negative adjustment.",
                       "Days with no collections produce a file with headers only."],
        "dependencies": ["Ledger close job finishes before 06:30 IST."],
        "open_questions": [],
        "out_of_scope": ["Intraday or real-time exports.", "Excel or PDF formats."],
    })
    prd.status, prd.approved_by, prd.approved_at, prd.created_at = "approved", meera.id, _at(20, 9), _at(19, 10)
    db.add(Approval(case_id=case.id, kind="prd", title=f"Approve PRD v1: {prd.title}", requested_from_role="approver",
                    details={"prd_id": prd.id, "version": 1, "summary": "Daily CSV export for Finance."},
                    status="approved", decided_by=meera.id, reason="Matches the ledger close. Go ahead.",
                    created_at=_at(19, 10), decided_at=_at(20, 9)))
    msg(meera, "Approved PRD v1. This matches how Finance closes the day.", _at(20, 9))
    t1 = Ticket(key=product.next_ticket_key(db), case_id=case.id, prd_id=prd.id, status="in_progress",
                title="Nightly CSV export job for daily collections",
                description="Generate the previous IST day's collections CSV at 07:00 IST from the ledger "
                            "(export.format, export.frequency).",
                acceptance_criteria=["File available by 07:00 IST", "Total matches /api/ledger/daily to the rupee",
                                     "Reversed payments excluded"], created_at=_at(20, 10))
    db.add(t1)
    db.flush()
    db.add(Ticket(key=product.next_ticket_key(db), case_id=case.id, prd_id=prd.id, status="todo",
                  title="Restrict export download to Finance and Ops managers",
                  description="Download permission for the daily export (export.access).",
                  acceptance_criteria=["Finance and Ops managers can download", "Everyone else gets 403"],
                  depends_on=[t1.id], created_at=_at(20, 10)))
    msg(None, "PRD v1 is approved and two tickets are open: **ENG-101** (nightly CSV job, in progress) and "
              "**ENG-102** (download access, waiting on ENG-101). I'll keep you posted as they move.",
        _at(20, 10, 5), kind="reply", author_type="agent")
    db.flush()
    return case


def find_prd(db: Session, case_id: int, version: int) -> PRD | None:
    return db.execute(select(PRD).where(PRD.case_id == case_id, PRD.version == version)).scalar_one_or_none()
