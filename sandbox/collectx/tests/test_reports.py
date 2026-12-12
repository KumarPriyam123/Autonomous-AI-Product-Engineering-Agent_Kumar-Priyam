from datetime import date

from collectx import reports


def test_csv_header_and_rows(conn):
    conn.execute("INSERT INTO payments VALUES (1,1,1,1000,'success','UPI','2026-12-10 06:00:00',NULL)")
    out = reports.daily_csv(conn, date(2026, 12, 10)).splitlines()
    assert out[0].startswith("payment_id,account_id,amount")
    assert len(out) == 2
