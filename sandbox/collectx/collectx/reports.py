"""Daily CSV export for Finance (PRD CR-1004: CSV, once daily at 07:00 IST)."""
from __future__ import annotations

import csv
import io
import sqlite3
from datetime import date


def daily_csv(conn: sqlite3.Connection, day: date) -> str:
    rows = conn.execute(
        """
        SELECT p.id, p.account_id, p.amount, p.status, p.mode, p.paid_at, a.name AS agent
        FROM payments p JOIN agents a ON a.id = p.agent_id
        WHERE date(datetime(p.paid_at, '+5 hours', '+30 minutes')) = ?
        ORDER BY p.paid_at
        """,
        (day.isoformat(),),
    ).fetchall()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["payment_id", "account_id", "amount", "status", "mode", "paid_at_utc", "agent"])
    for r in rows:
        w.writerow([r["id"], r["account_id"], r["amount"], r["status"], r["mode"], r["paid_at"], r["agent"]])
    return buf.getvalue()
