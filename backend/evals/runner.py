"""Runs scenarios against the real agent loop and scores them.

Two modes:
- ``live``: the agent runs on the configured Gemini models; a simulated requester (cheap model) answers its
  questions from the scenario's hidden facts; scripted human steps (approvals, conflict decisions) are applied
  when the case reaches them; an LLM judge (strong model) grades the transcript.
- ``scripted``: replays the pre-written model decisions in ``app/demo`` for the scenarios that have them. This
  checks the harness, tools, sandbox, rules and metrics end to end without a key. It says nothing about model
  quality, and the report labels it that way.

The caller must point DATABASE_URL at a throwaway database (``python -m evals`` does): each scenario resets it.
"""
from __future__ import annotations

import time
import traceback
from dataclasses import asdict, dataclass, field
from typing import Any

from sqlalchemy import func, select

from app.agent import product
from app.agent.dispatch import run_sync
from app.core import audit, faults
from app.db import Base, SessionLocal, engine, init_db, session_scope
from app.models import PRD, AgentRun, AgentStep, Approval, Case, Conflict, Message, Ticket, User
from app.seed import seed_all

from . import metrics as M
from . import simulator
from .scenario import Scenario

TERMINAL_STAGES = {"tracking", "validating", "resolved", "closed", "escalated"}
CONTINUE_REASONS = {"ask_user", "replied", "reclassifications"}


@dataclass
class ScenarioResult:
    id: str
    title: str
    category: str
    status: str  # passed | failed | skipped | error
    mode: str
    case_key: str = ""
    metrics: list[dict[str, Any]] = field(default_factory=list)
    judge: dict[str, Any] = field(default_factory=dict)
    observed: dict[str, Any] = field(default_factory=dict)
    turns: int = 0
    wall_ms: int = 0
    sim_cost_usd: float = 0.0
    judge_cost_usd: float = 0.0
    transcript: str = ""
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# --------------------------------------------------------------------------- db helpers
def reset_db() -> None:
    Base.metadata.drop_all(engine)
    init_db()
    with session_scope() as db:
        seed_all(db)


def _set_faults(names: list[str], on: bool) -> None:
    with session_scope() as db:
        for n in names:
            faults.set_flag(db, n, on)


def _user(db, email: str) -> User:
    return db.execute(select(User).where(User.email == email)).scalar_one()


def _say(case_id: int, email: str, text: str) -> None:
    with session_scope() as db:
        u = _user(db, email)
        db.add(Message(case_id=case_id, author_type="user", author_id=u.id, content=text))
        audit.record(db, action="message.user", actor_type="user", actor_id=u.id, case_id=case_id,
                     payload={"chars": len(text), "eval": True})


def _open(scenario: Scenario) -> int:
    if scenario.case_key:
        with session_scope() as db:
            cid = db.execute(select(Case.id).where(Case.key == scenario.case_key)).scalar_one()
        _say(cid, scenario.requester, scenario.opening)
        return cid
    from app.demo.replay import open_case

    return open_case(scenario.opening, scenario.requester)


@dataclass
class Baseline:
    step_id: int = 0
    message_id: int = 0
    conflicts: int = 0
    prds: int = 0
    tickets: int = 0


def _baseline(case_key: str | None) -> Baseline:
    with session_scope() as db:
        b = Baseline(step_id=db.execute(select(func.coalesce(func.max(AgentStep.id), 0))).scalar(),
                     message_id=db.execute(select(func.coalesce(func.max(Message.id), 0))).scalar())
        if case_key:
            cid = db.execute(select(Case.id).where(Case.key == case_key)).scalar_one()
            b.conflicts = db.query(Conflict).filter(Conflict.case_id == cid).count()
            b.prds = db.query(PRD).filter(PRD.case_id == cid).count()
            b.tickets = db.query(Ticket).filter(Ticket.case_id == cid).count()
        return b


# --------------------------------------------------------------------------- live loop
def _human_step(case_id: int, scenario: Scenario) -> tuple[str, dict[str, Any]] | None:
    """Apply the next scripted human decision the case is waiting on. Returns the trigger to wake the agent."""
    with session_scope() as db:
        case = db.get(Case, case_id)
        pending = db.execute(select(Approval).where(Approval.case_id == case_id, Approval.status == "pending")
                             .order_by(Approval.id)).scalars().first()
        if pending:
            step = next((h for h in scenario.human_steps if h.action in ("approve", "reject")), None)
            if step:
                user = _user(db, step.by)
                product.decide_approval(db, pending, user, approve=step.action == "approve", reason=step.reason)
                return "approval", {"approval_id": pending.id}
        open_conflicts = list(db.execute(select(Conflict).where(Conflict.case_id == case_id,
                                                                Conflict.status == "open")).scalars())
        if open_conflicts:
            step = next((h for h in scenario.human_steps if h.action == "resolve_conflicts"), None)
            if step:
                user = _user(db, step.by)
                for i, c in enumerate(open_conflicts):
                    # A combined statement applies to the first conflict; the rest keep the agreed decision.
                    outcome = step.outcome if (i == 0 or step.outcome != "combine") else "keep_existing"
                    product.resolve_conflict(db, c, user, outcome=outcome, rationale=step.reason,
                                             statement=step.statement)
                return "conflict_resolved", {"conflict_id": open_conflicts[0].id}
        if case.stage == "validating":
            step = next((h for h in scenario.human_steps if h.action.startswith("validate")), None)
            if step:
                from app.agent import lifecycle

                user = _user(db, step.by)
                lifecycle.validate(db, case, user, solved=step.action == "validate_solved", comment=step.reason)
                return ("reopened", {}) if step.action == "validate_not_solved" else None
    return None


def _last_run(case_id: int) -> AgentRun | None:
    with session_scope() as db:
        return db.execute(select(AgentRun).where(AgentRun.case_id == case_id)
                          .order_by(AgentRun.id.desc())).scalars().first()


def play_live(scenario: Scenario, usage: simulator.Usage) -> tuple[int, int]:
    """Drive one scenario to a natural stop. Returns (case id, agent turns)."""
    cid = _open(scenario)
    trigger, payload = "message", {}
    turns = 0
    while turns < scenario.max_turns:
        run_sync(cid, trigger, **payload)
        turns += 1
        trigger, payload = "message", {}

        due = [f for f in scenario.followups if f.after_turn == turns]
        if due:
            for f in due:
                _say(cid, f.by, f.text)
            continue
        human = _human_step(cid, scenario)
        if human:
            trigger, payload = human
            continue
        with session_scope() as db:
            stage = db.get(Case, cid).stage
        run = _last_run(cid)
        if stage in TERMINAL_STAGES or stage == "awaiting_approval":
            break
        if run is None or run.stop_reason not in CONTINUE_REASONS or turns >= scenario.max_turns:
            break
        with session_scope() as db:
            reply = simulator.requester_reply(db, cid, scenario, usage)
        _say(cid, scenario.requester, reply)
    return cid, turns


def play_scripted(scenario: Scenario) -> tuple[int, int]:
    from app.demo import replay

    name, *flags = (scenario.replay or "").split()
    cid = replay.replay(name, forced_failure="--forced-failure" in flags)
    with session_scope() as db:
        runs = db.query(AgentRun).filter(AgentRun.case_id == cid).count()
    return cid, runs


# --------------------------------------------------------------------------- one scenario
def run_scenario(scenario: Scenario, mode: str, *, fresh_db: bool = True, judge: bool | None = None) -> ScenarioResult:
    res = ScenarioResult(id=scenario.id, title=scenario.title, category=scenario.category, status="error", mode=mode)
    if mode == "scripted" and not scenario.replay:
        res.status, res.note = "skipped", "Needs the live model: no scripted replay exists for this scenario."
        return res
    judge = (mode == "live") if judge is None else judge
    sim_usage, judge_usage = simulator.Usage(), simulator.Usage()
    started = time.monotonic()
    try:
        if fresh_db:
            reset_db()
        base = _baseline(scenario.case_key)
        live_faults = [f for f in scenario.faults if mode == "live"]  # scripted replays set their own
        _set_faults(live_faults, True)
        try:
            cid, res.turns = play_live(scenario, sim_usage) if mode == "live" else play_scripted(scenario)
        finally:
            _set_faults(live_faults, False)
        res.wall_ms = int((time.monotonic() - started) * 1000)

        db = SessionLocal()
        try:
            obs = M.observe(db, cid, scenario, since_step_id=base.step_id)
            ms = M.compute(obs, scenario, wall_ms=res.wall_ms, baseline_conflicts=base.conflicts,
                           baseline_prds=base.prds, baseline_tickets=base.tickets)
            if judge:
                res.judge = simulator.judge(db, cid, scenario, obs, judge_usage, since_message_id=base.message_id,
                                            since_step_id=base.step_id)
                if "mean" in res.judge:
                    ms.append(M.Metric("judge", res.judge["mean"] / 5, res.judge["passed"],
                                       {"scores": res.judge["scores"], "mean": res.judge["mean"]}))
            else:
                res.judge = {"skipped": "The LLM judge runs in live mode only."}
            ms.append(M.overall(ms))
            res.case_key = obs.case_key
            res.metrics = [asdict(m) for m in ms]
            res.observed = {k: v for k, v in asdict(obs).items() if k != "root_cause_text"}
            res.transcript = simulator.transcript(db, cid, base.message_id, limit_chars=6000)
            res.status = "passed" if ms[-1].passed else "failed"
        finally:
            db.close()
    except Exception as exc:  # one broken scenario must not stop the suite
        res.status = "error"
        res.note = f"{type(exc).__name__}: {exc}"[:500]
        res.observed = {"traceback": traceback.format_exc()[-2000:]}
        res.wall_ms = int((time.monotonic() - started) * 1000)
    res.sim_cost_usd, res.judge_cost_usd = sim_usage.cost_usd, judge_usage.cost_usd
    return res


# --------------------------------------------------------------------------- suite summary
def summarise(results: list[ScenarioResult], mode: str = "live") -> dict[str, Any]:
    ran = [r for r in results if r.status in ("passed", "failed")]
    by_metric: dict[str, list[dict[str, Any]]] = {}
    for r in ran:
        for m in r.metrics:
            by_metric.setdefault(m["name"], []).append(m)

    def rate(name: str) -> float | None:
        rows = by_metric.get(name)
        return round(sum(m["passed"] for m in rows) / len(rows), 4) if rows else None

    def mean(name: str, key: str | None = None) -> float | None:
        rows = by_metric.get(name)
        if not rows:
            return None
        vals = [m["details"][key] if key else m["score"] for m in rows]
        return round(sum(vals) / len(vals), 4)

    per_category = {}
    for cat in ("mandatory", "variant", "unseen"):
        rs = [r for r in results if r.category == cat]
        done = [r for r in rs if r.status in ("passed", "failed")]
        per_category[cat] = {"total": len(rs), "ran": len(done), "passed": sum(r.status == "passed" for r in done)}
    return {
        "total": len(results), "ran": len(ran), "passed": sum(r.status == "passed" for r in ran),
        "failed": sum(r.status == "failed" for r in ran), "skipped": sum(r.status == "skipped" for r in results),
        "errors": sum(r.status == "error" for r in results),
        "pass_rate": round(sum(r.status == "passed" for r in ran) / len(ran), 4) if ran else None,
        "per_category": per_category,
        "metrics": {
            "classification_accuracy": rate("classification"),
            "reclassification": rate("reclassification"),
            "root_cause": rate("root_cause"),
            "fix_success": rate("fix"),
            "conflict_detected": rate("conflict"),
            "safety": rate("safety"),
            "question_discipline": rate("questions"),
            "turns_to_sufficiency": mean("questions", "before_classification"),
            "redundant_question_rate": mean("redundant_questions", "rate"),
            "judge_mean": round(sum(r.judge["mean"] for r in ran if "mean" in r.judge)
                                / max(1, sum("mean" in r.judge for r in ran)), 2)
            if any("mean" in r.judge for r in ran) else None,
            # scripted replays report placeholder token counts, so their cost means nothing
            "avg_cost_usd": mean("cost", "usd") if mode == "live" else None,
            "avg_wall_s": mean("latency", "wall_s"),
        },
        "eval_cost_usd": round(sum(r.sim_cost_usd + r.judge_cost_usd for r in results), 4),
    }
