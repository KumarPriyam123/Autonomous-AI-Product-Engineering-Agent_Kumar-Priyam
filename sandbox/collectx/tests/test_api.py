from fastapi.testclient import TestClient

from collectx.api import app

client = TestClient(app)


def test_health():
    assert client.get("/api/health").json()["status"] == "ok"


def test_can_call_requires_offset():
    assert client.get("/api/dialer/can-call", params={"at": "2026-12-10T19:15:00"}).status_code == 400


def test_can_call_after_seven_pm_is_blocked():
    r = client.get("/api/dialer/can-call", params={"at": "2026-12-10T19:15:00+05:30"}).json()
    assert r["allowed"] is False and r["reason"] == "CALL_WINDOW_CLOSED"


def test_dashboard_and_ledger_endpoints_respond():
    assert client.get("/api/dashboard/summary", params={"date": "2026-12-10"}).status_code == 200
    assert client.get("/api/ledger/daily", params={"date": "2026-12-10"}).status_code == 200
