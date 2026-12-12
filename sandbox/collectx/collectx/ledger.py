"""Finance ledger: the source of truth for collected amounts (maintained by Finance)."""
from __future__ import annotations

import sqlite3
from datetime import date


def daily_total(conn: sqlite3.Connection, day: date) -> dict:
    """Collected amount for an IST calendar day, excluding reversals."""
    row = conn.execute(
        """
        SELECT COALESCE(ROUND(SUM(amount), 2), 0) AS total, COUNT(*) AS n
        FROM payments
        WHERE status = 'success'
          AND date(datetime(paid_at, '+5 hours', '+30 minutes')) = ?
        """,
        (day.isoformat(),),
    ).fetchone()
    return {"date": day.isoformat(), "collected_amount": row["total"], "payments_count": row["n"],
            "basis": "IST calendar day, successful payments only"}
