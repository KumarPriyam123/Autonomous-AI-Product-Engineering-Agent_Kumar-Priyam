"""WhatsApp payment reminders."""
from __future__ import annotations

import sqlite3

from .core import load_config


def send_status(conn: sqlite3.Connection, day: str) -> dict:
    """Delivery funnel for reminders sent on an IST day (YYYY-MM-DD)."""
    rows = conn.execute(
        """
        SELECT status, error_code, COUNT(*) AS n FROM whatsapp_messages
        WHERE date(datetime(sent_at, '+5 hours', '+30 minutes')) = ?
        GROUP BY status, error_code
        """,
        (day,),
    ).fetchall()
    cfg = load_config("whatsapp.yaml")
    return {"date": day, "template": cfg.get("template"), "breakdown": [dict(r) for r in rows]}


def should_send(opt_in: int) -> bool:
    return bool(opt_in)
