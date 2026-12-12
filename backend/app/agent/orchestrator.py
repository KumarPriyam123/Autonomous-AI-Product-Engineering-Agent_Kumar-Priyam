"""Case orchestrator: the agent loop.

PHASE 1 PLACEHOLDER. The real loop (context builder -> Gemini with stage tools ->
policy check -> tool gateway -> persist step -> repeat) is built in Phase 2. This
stub keeps the API and UI contract stable: it records an agent run and posts an
acknowledgement so the end-to-end plumbing (API -> background run -> DB -> SSE
-> UI) can be exercised today.
"""
from __future__ import annotations

from typing import Any

from ..core import audit, events
from ..db import session_scope
from ..models import AgentRun, Case, Message, utcnow


def run_case(case_id: int, trigger: str, **payload: Any) -> None:
    with session_scope() as db:
        case = db.get(Case, case_id)
        if not case:
            return
        run = AgentRun(case_id=case.id, trigger=trigger, status="running")
        db.add(run)
        case.agent_busy = True
        db.flush()
        events.publish(events.channel_for_case(case.id), "run.started", {"run_id": run.id, "trigger": trigger})

        msg = Message(
            case_id=case.id,
            author_type="agent",
            content=(
                f"Thanks, I've opened **{case.key}** and saved your report. "
                "The investigation agent is not wired up yet in this build (it arrives in Phase 2), "
                "so nothing else will happen on this case for now."
            ),
            meta={"kind": "ack", "placeholder": True},
        )
        db.add(msg)
        run.status = "done"
        run.stop_reason = "placeholder"
        run.finished_at = utcnow()
        case.agent_busy = False
        audit.record(db, action="agent.run", actor_type="agent", case_id=case.id,
                     payload={"run_id": run.id, "trigger": trigger, "placeholder": True})
        db.flush()
        events.publish(events.channel_for_case(case.id), "message.created",
                       {"id": msg.id, "author_type": "agent", "content": msg.content, "meta": msg.meta,
                        "created_at": msg.created_at})
        events.publish(events.channel_for_case(case.id), "run.finished", {"run_id": run.id, "status": run.status})
