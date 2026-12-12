"""Saving eval results to the app database and to the committed report files."""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.models import EvalResult, EvalRun

RESULTS_DIR = Path(__file__).resolve().parent / "results"
LATEST_JSON = RESULTS_DIR / "latest.json"


class Store:
    """Writes to the app database (a different database from the one scenarios run in)."""

    def __init__(self, url: str):
        kw = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {"pool_pre_ping": True}
        if url.startswith("sqlite"):
            path = url.split("///", 1)[-1]
            if path and path != ":memory:":
                Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_engine(url, future=True, **kw)
        EvalRun.__table__.create(self.engine, checkfirst=True)
        EvalResult.__table__.create(self.engine, checkfirst=True)
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False, future=True)

    def start(self, run_id: int | None, label: str, config: dict[str, Any], total: int) -> int:
        with self.Session() as db:
            run = db.get(EvalRun, run_id) if run_id else None
            if run is None:
                run = EvalRun(label=label)
                db.add(run)
            run.label = label or run.label
            run.model_config_json = config
            run.status = "running"
            run.summary = {"total": total, "done": 0}
            db.commit()
            return run.id

    def add_result(self, run_id: int, result: dict[str, Any], done: int) -> None:
        with self.Session() as db:
            _write_result(db, run_id, result)
            run = db.get(EvalRun, run_id)
            run.summary = {**(run.summary or {}), "done": done}
            db.commit()

    def finish(self, run_id: int, summary: dict[str, Any], status: str = "done") -> None:
        with self.Session() as db:
            run = db.get(EvalRun, run_id)
            run.summary = {**summary, "done": summary.get("total", 0)}
            run.status = status
            run.finished_at = datetime.now(UTC)
            db.commit()

    def fail(self, run_id: int, error: str) -> None:
        with self.Session() as db:
            run = db.get(EvalRun, run_id)
            if run:
                run.status = "failed"
                run.summary = {**(run.summary or {}), "error": error[:500]}
                run.finished_at = datetime.now(UTC)
                db.commit()


def _write_result(db: Session, run_id: int, r: dict[str, Any]) -> None:
    """One row per metric, plus a ``scenario`` row that carries the whole result for the detail view."""
    head = {k: r.get(k) for k in ("title", "category", "status", "mode", "case_key", "judge", "observed", "turns",
                                   "wall_ms", "sim_cost_usd", "judge_cost_usd", "transcript", "note")}
    overall = next((m for m in r.get("metrics", []) if m["name"] == "overall"), None)
    db.add(EvalResult(run_id=run_id, scenario_id=r["id"], metric="scenario",
                      score=overall["score"] if overall else 0.0, passed=r.get("status") == "passed", details=head))
    for m in r.get("metrics", []):
        db.add(EvalResult(run_id=run_id, scenario_id=r["id"], metric=m["name"], score=float(m["score"]),
                          passed=bool(m["passed"]), details=m.get("details") or {}))


def import_baseline_if_empty(db: Session, path: Path = LATEST_JSON) -> int | None:
    """Show the committed results on a fresh install (e.g. the first Azure deploy) until a run happens there."""
    if not path.exists() or db.execute(select(EvalRun.id).limit(1)).first():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    run = EvalRun(label=f"{data.get('label', 'Committed results')} (imported from the repo)",
                  model_config_json=data.get("config", {}), status="done", summary=data.get("summary", {}))
    started = data.get("started_at")
    if started:
        run.started_at = datetime.fromisoformat(started)
    finished = data.get("finished_at")
    if finished:
        run.finished_at = datetime.fromisoformat(finished)
    db.add(run)
    db.flush()
    for r in data.get("results", []):
        _write_result(db, run.id, r)
    db.commit()
    return run.id
