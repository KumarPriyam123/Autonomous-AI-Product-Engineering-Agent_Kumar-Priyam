"""Read-only HTTP API of CollectX (what the agent calls through call_api_readonly)."""
from __future__ import annotations

from datetime import date, datetime

from fastapi import FastAPI, HTTPException

from . import dashboard, dialer, emi, ledger, whatsapp
from .core import connect, load_config
from .seed import ensure_built

ensure_built()
app = FastAPI(title="CollectX (sandbox)", version="4.12.0")


def _day(s: str) -> date:
    try:
        return date.fromisoformat(s)
    except ValueError as exc:
        raise HTTPException(400, "date must be YYYY-MM-DD") from exc


@app.get("/api/dashboard/summary")
def dashboard_summary(date: str):
    with connect(readonly=True) as conn:
        return dashboard.daily_summary(conn, _day(date))


@app.get("/api/dashboard/leaderboard")
def dashboard_leaderboard(date: str, size: int = 10):
    with connect(readonly=True) as conn:
        return dashboard.leaderboard(conn, _day(date), size)


@app.get("/api/ledger/daily")
def ledger_daily(date: str):
    with connect(readonly=True) as conn:
        return ledger.daily_total(conn, _day(date))


@app.get("/api/dialer/can-call")
def dialer_can_call(at: str):
    """at: ISO timestamp with offset, e.g. 2026-12-10T19:15:00+05:30"""
    try:
        now = datetime.fromisoformat(at)
    except ValueError as exc:
        raise HTTPException(400, "at must be an ISO timestamp with offset") from exc
    if now.tzinfo is None:
        raise HTTPException(400, "timestamp must include a UTC offset")
    allowed, reason = dialer.can_call(now)
    return {"allowed": allowed, "reason": reason, "config": load_config("calling_hours.yaml")}


@app.get("/api/whatsapp/status")
def whatsapp_status(date: str):
    with connect(readonly=True) as conn:
        return whatsapp.send_status(conn, _day(date).isoformat())


@app.get("/api/emi/schedule")
def emi_schedule(total: float, n: int):
    parts = emi.split_amount(total, n)
    return {"total": total, "instalments": parts, "sum": round(sum(parts), 2)}


@app.get("/api/health")
def health():
    return {"status": "ok", "version": app.version}
