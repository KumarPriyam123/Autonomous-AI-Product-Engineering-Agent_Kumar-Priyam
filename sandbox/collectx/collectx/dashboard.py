"""Collection dashboard aggregates.

Business definitions live in the Finance & Ops metric glossary: collected amount
excludes reversals and days are calendar days in IST.
"""
from __future__ import annotations

import sqlite3
from datetime import date


def daily_summary(conn: sqlite3.Connection, day: date) -> dict:
    """Totals shown on the dashboard for one day."""
    rows = conn.execute(
        """
        SELECT amount, status, agent_id
        FROM payments
        WHERE date(paid_at) = ?
        """,
        (day.isoformat(),),
    ).fetchall()

    collected = round(sum(r["amount"] for r in rows), 2)
    reversals = round(sum(r["amount"] for r in rows if r["status"] == "reversed"), 2)
    due = conn.execute(
        "SELECT COALESCE(SUM(amount_due), 0) FROM dues WHERE due_date = ?", (day.isoformat(),)
    ).fetchone()[0]
    efficiency = round(collected / due * 100, 1) if due else 0.0
    return {
        "date": day.isoformat(),
        "collected_amount": collected,
        "reversals": reversals,
        "payments_count": len(rows),
        "amount_due": round(due, 2),
        "collection_efficiency_pct": efficiency,
    }


def leaderboard(conn: sqlite3.Connection, day: date, size: int = 10) -> list[dict]:
    rows = conn.execute(
        """
        SELECT a.name AS agent, ROUND(SUM(p.amount), 2) AS collected, COUNT(*) AS payments
        FROM payments p JOIN agents a ON a.id = p.agent_id
        WHERE date(p.paid_at) = ? AND p.status = 'success'
        GROUP BY a.name ORDER BY collected DESC LIMIT ?
        """,
        (day.isoformat(), size),
    ).fetchall()
    return [dict(r) for r in rows]
