"""Case orchestrator: the agent loop.

One run = load case -> build context -> pick the stage's prompt and tools ->
ask the model -> check every proposed call with the policy engine -> execute the
allowed ones through the tool gateway -> persist each step -> repeat, until the
agent asks the requester something, replies, escalates, needs an approval, or a
budget is hit.

Rules the loop enforces in code (never left to the model):
- every LLM call and every tool call (allowed, denied or failed) is an ``agent_steps``
  row with tokens, cost and latency, committed immediately and streamed over SSE;
- a denied call is fed back to the model with the reason, so it can change approach;
- malformed model output gets up to two repair prompts, then the case escalates;
- a budget hit or an LLM outage escalates with a message to the requester and a
  notification to the owning role. A run never stops silently.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core import audit, events, faults
from ..db import SessionLocal
from ..llm.base import LLMError, LLMResponse, ToolCall, ToolResult, ToolSpec, Turn, Usage
from ..llm.router import cost_usd, get_router
from ..models import AgentRun, AgentStep, Approval, Case, utcnow
from ..schemas import StepOut
from . import actions, context, prompts
from .policy import PolicyEngine, RunCounters, get_policy
from .tools import registry

log = logging.getLogger("credresolve.agent")

END_TURN_TOOLS = ("ask_user", "request_approval", "escalate")  # executed after any other calls in the same reply
MAX_REPAIRS = 2
MAX_RECLASSIFICATIONS_PER_RUN = 2  # flip-flop guard; normal stage progress is not limited
WHY_PROPERTY = {"type": "string", "description": "One short sentence: why this call is the right next step."}


@dataclass
class RunState:
    run: AgentRun
    counters: RunCounters = field(default_factory=RunCounters)
    step_no: int = 0
    repairs: int = 0
    reclassifications: int = 0
    malformed_injected: bool = False
    stop_reason: str = ""


# --------------------------------------------------------------------------- helpers
def _specs(names: list[str]) -> list[ToolSpec]:
    """Tool specs for the stage, each with an optional ``why`` argument for explainability."""
    out = []
    for spec in registry.specs_for(names):
        params = dict(spec.parameters)
        params["properties"] = {**params.get("properties", {}), "why": WHY_PROPERTY}
        out.append(ToolSpec(spec.name, spec.description, params))
    return out


def _malformed(resp: LLMResponse) -> str | None:
    if "MALFORMED" in (resp.finish_reason or "").upper():
        return "the function call was malformed"
    if resp.tool_calls:
        return None
    if "MAX_TOKENS" in (resp.finish_reason or "").upper():
        return ("it hit the output length limit before finishing; keep each call smaller (for example, change "
                "only the lines that need to change)")
    text = (resp.text or "").strip()
    if not text:
        return "it was empty"
    if (text.startswith(("{", "[", "```json", "```tool"))
            or re.search(r"\b(tool_call|function_call|tool_code)\b", text)
            or re.fullmatch(r"[a-z_]+\(.*\)", text, flags=re.S)):
        return "it looked like a function call written as text instead of a real function call"
    return None


def _injected_garbage(model: str) -> LLMResponse:
    return LLMResponse(text='{"tool_call": "ask_user", "args": {"questions": [{"text": "What', tool_calls=[],
                       usage=Usage(), model=f"{model} (fault: llm_malformed)", latency_ms=0,
                       finish_reason="FAULT_INJECTED")


class Loop:
    def __init__(self, db: Session, case: Case, trigger: str, payload: dict[str, Any]):
        self.db = db
        self.case = case
        self.trigger = trigger
        self.payload = payload
        self.policy: PolicyEngine = get_policy()
        self.channel = events.channel_for_case(case.id)
        self.ctx = registry.ToolContext(db=db, case=case, actor=case.requester)

    # ---------------------------------------------------------------- persistence
    def publish(self, event: str, data: dict[str, Any]) -> None:
        events.publish(self.channel, event, data)

    def commit(self) -> None:
        """Commit, then publish what tools queued (so a UI refetch always sees the new rows)."""
        self.db.commit()
        pending, self.ctx.pending_events = self.ctx.pending_events, []
        for ev, data in pending:
            self.publish(ev, data)

    def step(self, st: RunState, **kw: Any) -> AgentStep:
        st.step_no += 1
        row = AgentStep(case_id=self.case.id, run_id=st.run.id, step_no=st.step_no, **kw)
        self.db.add(row)
        self.db.flush()
        self.commit()
        self.publish("step", StepOut.model_validate(row).model_dump(mode="json"))
        return row

    def charge(self, resp: LLMResponse) -> float:
        cost = cost_usd(resp.model, resp.usage.tokens_in, resp.usage.tokens_out)
        self.case.tokens_in += resp.usage.tokens_in
        self.case.tokens_out += resp.usage.tokens_out
        self.case.cost_usd = round(self.case.cost_usd + cost, 6)
        return cost

    # ---------------------------------------------------------------- escalation
    def force_escalate(self, st: RunState, reason: str, detail: str, to_role: str | None = None,
                       technical: str = "") -> None:
        """Escalation decided by code (budget, outage, repeated malformed output). ``detail`` is shown to the
        requester; ``technical`` (raw provider errors) goes only to the activity log."""
        to_role = to_role or ("pm" if self.case.stage == "product" else "engineer")
        if self.case.stage == "escalated":
            actions.post_message(self.db, self.case,
                                 f"I've saved your message. This case is with a human owner ({reason}); "
                                 "they'll pick it up from here.",
                                 meta={"kind": "escalation", "reason": reason, "source": "system", "repeat": True},
                                 emit=self.ctx.emit)
        else:
            summary = self.case.summary or "No summary was written yet; the conversation above has the details."
            actions.escalate(
                self.db, self.case, reason=reason, to_role=to_role, source="system", emit=self.ctx.emit,
                message=(f"I've handed this case to the **{to_role}** team because {detail}\n\n"
                         f"**Where it stands:** {summary}\n\nNothing is lost: every step so far is in the "
                         "activity log, and the owner can continue from here."),
            )
        st.stop_reason = st.stop_reason or reason.replace(" ", "_")
        self.step(st, kind="policy", tool_name="escalate", result_status="escalated", reasoning=reason,
                  result_preview=f"{detail} {technical}".strip())

    # ---------------------------------------------------------------- tool calls
    def _granted_approval(self, name: str) -> Approval | None:
        """An approved, not yet used approval for this tool on this case (one approval = one call)."""
        rows = self.db.execute(select(Approval).where(Approval.case_id == self.case.id, Approval.kind == "tool_call",
                                                      Approval.status == "approved")
                               .order_by(Approval.id)).scalars()
        return next((a for a in rows if (a.details or {}).get("tool") == name
                     and not (a.details or {}).get("consumed")), None)

    def handle_call(self, st: RunState, call: ToolCall) -> ToolResult:
        args = dict(call.args or {})
        why = str(args.pop("why", "") or "")[:500]
        name = call.name
        if registry.get_tool(name) is None:
            reason = f"'{name}' is not a tool you have. Use only the functions offered."
            self.step(st, kind="policy", tool_name=name, tool_args=args, result_status="denied",
                      reasoning=why, result_preview=reason)
            return ToolResult(name, {"error": f"Denied by policy: {reason}"}, call.id)

        granted = self._granted_approval(name)
        decision = self.policy.check(tool=name, stage=self.case.stage, actor_role=self.case.requester.role,
                                     counters=st.counters, case_cost_usd=self.case.cost_usd,
                                     approved=granted is not None)
        if granted is not None and decision.verdict == "allow":
            granted.details = {**(granted.details or {}), "consumed": True}
        if decision.verdict == "deny":
            self.step(st, kind="policy", tool_name=name, tool_args=args, result_status="denied",
                      reasoning=why, result_preview=decision.reason)
            audit.record(self.db, action="policy.denied", actor_type="agent", case_id=self.case.id,
                         payload={"tool": name, "reason": decision.reason})
            return ToolResult(name, {"error": f"Denied by policy: {decision.reason}"}, call.id)

        if decision.verdict == "needs_approval":
            appr = Approval(case_id=self.case.id, kind="tool_call", title=f"Agent wants to run {name}",
                            details={"tool": name, "args": args, "why": why, "stage_before": self.case.stage},
                            requested_from_role=decision.approver_role)
            self.db.add(appr)
            self.case.stage = "awaiting_approval"
            actions.notify_role(self.db, self.case, decision.approver_role, kind="approval",
                                title=f"{self.case.key}: approval needed for {name}", body=why)
            actions.post_message(self.db, self.case,
                                 f"The next step (**{name}**) needs approval from {decision.approver_role}. "
                                 "I've asked for it and will continue once it is decided.",
                                 meta={"kind": "approval_requested", "tool": name}, emit=self.ctx.emit)
            self.ctx.emit("case.updated", actions.case_payload(self.case))
            self.step(st, kind="policy", tool_name=name, tool_args=args, result_status="needs_approval",
                      reasoning=why, result_preview=decision.reason)
            self.ctx.end_turn = "approval"
            return ToolResult(name, {"status": "pending approval", "reason": decision.reason}, call.id)

        outcome = registry.execute(self.ctx, name, args, fault_check=lambda n: faults.tool_fault(self.db, n))
        st.counters.calls_per_tool[name] = st.counters.calls_per_tool.get(name, 0) + 1
        if name == "ask_user" and outcome.ok:
            st.counters.questions_this_turn += 1
        if name == "set_classification" and outcome.ok and outcome.data.get("previous_label"):
            st.reclassifications += 1
        self.step(st, kind="tool", tool_name=name, tool_args=args,
                  result_status="ok" if outcome.ok else "error", reasoning=why,
                  result_preview=context.preview(outcome.for_model()), latency_ms=outcome.latency_ms)
        if not outcome.ok:
            audit.record(self.db, action="tool.error", actor_type="agent", case_id=self.case.id,
                         payload={"tool": name, "error": outcome.error[:300]})
        return ToolResult(name, outcome.for_model(), call.id)

    # ---------------------------------------------------------------- the loop
    def run(self, st: RunState) -> None:
        max_steps = int(self.policy.budgets.get("max_steps_per_run", 40))
        max_cost = float(self.policy.budgets.get("max_cost_usd_per_case", 1.5))
        try:
            router = get_router()
        except Exception as exc:  # e.g. GEMINI_API_KEY missing
            self.force_escalate(st, "AI model not configured",
                                f"the AI model is not available ({exc}). An admin needs to configure it.", "admin")
            return

        ctx0 = context.build(self.db, self.case, trigger=self.trigger)
        turns: list[Turn] = list(ctx0.turns)

        while True:
            if self.case.cost_usd >= max_cost:
                self.force_escalate(st, "case budget reached",
                                    f"this case has used its model budget (${self.case.cost_usd:.2f} of "
                                    f"${max_cost:.2f}).")
                return
            if st.counters.steps >= max_steps:
                self.force_escalate(st, "step budget reached",
                                    f"I used the maximum of {max_steps} reasoning steps for one turn without "
                                    "reaching a conclusion.")
                return
            st.counters.steps += 1

            system, _ = context.build_system(self.db, self.case)
            tools = _specs(self.policy.tools_for_stage(self.case.stage))

            if not st.malformed_injected and faults.is_enabled(self.db, "llm_malformed"):
                st.malformed_injected = True
                resp = _injected_garbage(router.model_for("agent"))
            else:
                try:
                    # each repair doubles the output budget: thinking plus a full patch can outgrow the default
                    budget = get_settings().llm_max_output_tokens * (2 ** min(st.repairs, 2))
                    resp = router.generate(tier="agent", system=system, turns=turns, tools=tools,
                                           max_output_tokens=budget)
                except LLMError as exc:
                    self.force_escalate(st, "AI model unavailable",
                                        "none of the AI models I can use answered, even after retries.", "admin",
                                        technical=str(exc))
                    return

            cost = self.charge(resp)
            problem = _malformed(resp)
            self.step(st, kind="llm", model=resp.model, result_status="malformed" if problem else "ok",
                      reasoning=(resp.text or "")[:1500],
                      result_preview=(f"Malformed output: {problem}" if problem else
                                      ", ".join(c.name for c in resp.tool_calls) or "reply"),
                      tokens_in=resp.usage.tokens_in, tokens_out=resp.usage.tokens_out, cost_usd=cost,
                      latency_ms=resp.latency_ms)

            if problem:
                st.repairs += 1
                if st.repairs > MAX_REPAIRS:
                    self.force_escalate(st, "malformed model output",
                                        f"the AI model kept returning unusable output ({problem}).")
                    return
                turns += [Turn(role="model", text=resp.text or "(empty)"),
                          Turn(role="user", text=prompts.MALFORMED_REPAIR.format(problem=problem))]
                continue

            if not resp.tool_calls:  # plain reply ends the turn
                actions.post_message(self.db, self.case, resp.text, meta={"kind": "reply"}, emit=self.ctx.emit)
                st.stop_reason = "replied"
                self.commit()
                return

            calls = sorted(resp.tool_calls, key=lambda c: c.name in END_TURN_TOOLS)
            turns.append(Turn(role="model", text=resp.text, tool_calls=resp.tool_calls, raw=resp.raw_turn))
            results: list[ToolResult] = []
            for call in calls:
                if self.ctx.end_turn:
                    results.append(ToolResult(call.name, {"skipped": "turn already ended"}, call.id))
                    continue
                results.append(self.handle_call(st, call))
            # keep provider order of results aligned with the calls
            order = {id(c): i for i, c in enumerate(resp.tool_calls)}
            paired = sorted(zip(calls, results, strict=True), key=lambda p: order[id(p[0])])
            turns.append(Turn(role="tool", tool_results=[r for _, r in paired]))
            self.commit()

            if self.ctx.end_turn:
                st.stop_reason = self.ctx.end_turn
                return
            if st.reclassifications > MAX_RECLASSIFICATIONS_PER_RUN:
                st.stop_reason = "reclassifications"
                actions.post_message(self.db, self.case,
                                     "I've changed my view of this case several times in one go, so I'm pausing "
                                     "here. Tell me if anything above looks wrong.",
                                     meta={"kind": "reply"}, emit=self.ctx.emit)
                self.commit()
                return


# --------------------------------------------------------------------------- entry point
def run_case(case_id: int, trigger: str, **payload: Any) -> None:
    db = SessionLocal()
    try:
        case = db.get(Case, case_id)
        if not case or (case.stage == "closed" and trigger != "message"):
            return
        run = AgentRun(case_id=case.id, trigger=trigger, status="running")
        db.add(run)
        case.agent_busy = True
        db.commit()
        loop = Loop(db, case, trigger, payload)
        loop.ctx.run_id = run.id
        loop.publish("run.started", {"run_id": run.id, "trigger": trigger})
        loop.publish("case.updated", actions.case_payload(case))
        st = RunState(run=run)
        try:
            loop.run(st)
            run.status = "budget" if "budget" in st.stop_reason else "done"
        except Exception as exc:  # a bug in the loop must still leave the case usable
            log.exception("agent run %s crashed", run.id)
            db.rollback()
            run.status = "failed"
            run.error = f"{type(exc).__name__}: {exc}"[:2000]
            try:
                loop.force_escalate(st, "internal error", "I hit an internal error while working on it.")
            except Exception:
                log.exception("could not escalate after crash")
                db.rollback()
        run.stop_reason = st.stop_reason or run.status
        run.finished_at = utcnow()
        case.agent_busy = False
        audit.record(db, action="agent.run", actor_type="agent", case_id=case.id,
                     payload={"run_id": run.id, "trigger": trigger, "status": run.status,
                              "stop_reason": run.stop_reason, "steps": st.step_no})
        loop.commit()
        loop.publish("run.finished", {"run_id": run.id, "status": run.status, "stop_reason": run.stop_reason})
        loop.publish("case.updated", actions.case_payload(case))
    finally:
        db.close()
