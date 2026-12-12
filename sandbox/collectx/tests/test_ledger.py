from datetime import date

from collectx import ledger


def test_ledger_uses_ist_day_and_excludes_reversals(conn):
    rows = [
        (1, 1, 1, 1000, "success", "UPI", "2026-12-09 19:00:00", None),  # 00:30 IST on 10 Dec
        (2, 1, 1, 2000, "success", "UPI", "2026-12-10 08:00:00", None),  # 13:30 IST on 10 Dec
        (3, 1, 1, 500, "reversed", "NACH", "2026-12-10 09:00:00", "NACH bounce"),
        (4, 1, 1, 300, "success", "UPI", "2026-12-10 19:00:00", None),  # 00:30 IST on 11 Dec
    ]
    conn.executemany("INSERT INTO payments VALUES (?,?,?,?,?,?,?,?)", rows)
    t = ledger.daily_total(conn, date(2026, 12, 10))
    assert t["collected_amount"] == 3000
    assert t["payments_count"] == 2
