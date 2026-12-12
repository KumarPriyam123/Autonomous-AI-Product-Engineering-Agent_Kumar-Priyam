from datetime import date

from collectx import dashboard


def _pay(conn, pid, amount, paid_at, status="success", agent=1):
    conn.execute("INSERT INTO payments VALUES (?,?,?,?,?,?,?,?)",
                 (pid, 1, agent, amount, status, "UPI", paid_at, None))


def test_summary_sums_payments_for_the_day(conn):
    _pay(conn, 1, 1000, "2026-12-10 06:00:00")
    _pay(conn, 2, 2500, "2026-12-10 09:30:00")
    _pay(conn, 3, 700, "2026-12-11 06:00:00")
    conn.execute("INSERT INTO dues (account_id, due_date, amount_due) VALUES (1, '2026-12-10', 7000)")
    s = dashboard.daily_summary(conn, date(2026, 12, 10))
    assert s["collected_amount"] == 3500
    assert s["payments_count"] == 2
    assert s["collection_efficiency_pct"] == 50.0


def test_efficiency_zero_when_nothing_due(conn):
    _pay(conn, 1, 1000, "2026-12-10 06:00:00")
    assert dashboard.daily_summary(conn, date(2026, 12, 10))["collection_efficiency_pct"] == 0.0


def test_leaderboard_orders_by_collected(conn):
    _pay(conn, 1, 1000, "2026-12-10 06:00:00", agent=1)
    _pay(conn, 2, 3000, "2026-12-10 07:00:00", agent=2)
    board = dashboard.leaderboard(conn, date(2026, 12, 10))
    assert [r["agent"] for r in board] == ["Bhavna Pawar", "Amit Kale"]
