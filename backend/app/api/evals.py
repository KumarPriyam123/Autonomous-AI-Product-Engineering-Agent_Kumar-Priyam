"""Evaluation results and runs (the /evals screen).

A run executes ``python -m evals run`` in a child process: scenarios reset their own
throwaway database there, so an eval can never touch live cases, and the child writes
its results back into this database as each scenario finishes.
"""
from __future__ import annotations

import logging
import subprocess
import sys
import threading
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import BACKEND_DIR, get_settings
from ..core import audit
from ..core.security import require
from ..db import get_db
from ..models import EvalResult, EvalRun, User

router = APIRouter(prefix="/api/evals", tags=["evals"])
DB = Annotated[Session, Depends(get_db)]
log = logging.getLogger("credresolve.evals")

_procs: dict[int, subprocess.Popen] = {}
_lock = threading.Lock()


class EvalRunIn(BaseModel):
    mode: Literal["scripted", "live"] = "scripted"
    scenario_ids: list[str] = Field(default_factory=list, max_length=50)
    label: str = Field(default="", max_length=100)


def _run_out(r: EvalRun) -> dict[str, Any]:
    return {"id": r.id, "label": r.label, "status": r.status, "config": r.model_config_json or {},
            "summary": r.summary or {}, "started_at": r.started_at, "finished_at": r.finished_at}


def _alive(run_id: int) -> bool:
    p = _procs.get(run_id)
    return p is not None and p.poll() is None


def mark_interrupted(db: Session) -> None:
    """On startup: a run left 'running' by a previous process will never finish."""
    for r in db.execute(select(EvalRun).where(EvalRun.status.in_(("running", "queued")))).scalars():
        r.status = "interrupted"
        r.finished_at = datetime.now(UTC)
    db.commit()


@router.get("/scenarios")
def scenarios(user: Annotated[User, Depends(require("metrics.read"))]) -> list[dict[str, Any]]:
    from evals.scenario import load_all

    return [{"id": s.id, "title": s.title, "category": s.category, "scenario_no": s.scenario_no,
             "requester": s.requester, "opening": s.opening, "replayable": bool(s.replay), "faults": s.faults,
             "tags": s.tags, "expect": s.expect.model_dump(), "judge_focus": s.judge_focus}
            for s in load_all()]


@router.get("/runs")
def runs(db: DB, user: Annotated[User, Depends(require("metrics.read"))]) -> list[dict[str, Any]]:
    rows = db.execute(select(EvalRun).order_by(EvalRun.id.desc()).limit(30)).scalars()
    out = []
    for r in rows:
        if r.status == "running" and r.id in _procs and not _alive(r.id):
            db.refresh(r)  # the child may have just finished; trust what it wrote
            if r.status == "running":
                r.status = "failed"
                r.summary = {**(r.summary or {}), "error": "The eval process exited early. See the API logs."}
                db.commit()
        out.append(_run_out(r))
    return out


@router.get("/runs/{run_id}")
def run_detail(run_id: int, db: DB, user: Annotated[User, Depends(require("metrics.read"))]) -> dict[str, Any]:
    r = db.get(EvalRun, run_id)
    if not r:
        raise HTTPException(404, "No such eval run")
    by_scenario: dict[str, dict[str, Any]] = {}
    for row in db.execute(select(EvalResult).where(EvalResult.run_id == run_id).order_by(EvalResult.id)).scalars():
        sc = by_scenario.setdefault(row.scenario_id, {"id": row.scenario_id, "metrics": []})
        if row.metric == "scenario":
            sc.update(row.details or {})
            sc["score"] = row.score
        else:
            sc["metrics"].append({"name": row.metric, "score": row.score, "passed": row.passed,
                                  "details": row.details or {}})
    return {**_run_out(r), "results": list(by_scenario.values())}


@router.post("/runs")
def start_run(body: EvalRunIn, db: DB, user: Annotated[User, Depends(require("eval.run"))]) -> dict[str, Any]:
    s = get_settings()
    if body.mode == "live" and not (s.llm_provider == "gemini" and s.gemini_api_key):
        raise HTTPException(400, "Live evals need GEMINI_API_KEY on the server. Scripted mode works without it.")
    if body.scenario_ids:
        from evals.scenario import by_id

        try:
            by_id(body.scenario_ids)
        except KeyError as exc:
            raise HTTPException(400, str(exc)) from exc
    with _lock:
        if any(_alive(rid) for rid in _procs):
            raise HTTPException(409, "An eval run is already in progress. Wait for it to finish.")
        label = body.label or f"{body.mode} · {datetime.now(UTC):%d %b %Y %H:%M} UTC · by {user.name}"
        run = EvalRun(label=label, status="queued", model_config_json={"mode": body.mode},
                      summary={"total": len(body.scenario_ids) or None, "done": 0})
        db.add(run)
        db.flush()
        audit.record(db, action="eval.started", actor_type="user", actor_id=user.id,
                     payload={"run_id": run.id, "mode": body.mode, "scenarios": body.scenario_ids or "all"})
        db.commit()
        cmd = [sys.executable, "-m", "evals", "run", "--mode", body.mode, "--run-id", str(run.id),
               "--store-url", s.database_url, "--label", label]
        if body.scenario_ids:
            cmd += ["--only", *body.scenario_ids]
        log_dir = s.patches_dir.parent / "eval-logs"
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
            with open(log_dir / f"run-{run.id}.log", "wb") as out:  # the child keeps its own handle
                _procs[run.id] = subprocess.Popen(cmd, cwd=BACKEND_DIR, stdout=out, stderr=subprocess.STDOUT)
        except OSError as exc:
            run.status = "failed"
            run.summary = {"error": f"Could not start the eval process: {exc}"}
            db.commit()
            raise HTTPException(500, "Could not start the eval process") from exc
    log.info("eval run %s started (%s)", run.id, body.mode)
    return _run_out(run)
