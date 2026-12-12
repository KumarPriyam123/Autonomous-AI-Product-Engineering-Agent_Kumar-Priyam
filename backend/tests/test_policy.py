from pathlib import Path

from app.agent.policy import PolicyEngine, RunCounters

POLICY = Path(__file__).resolve().parents[1] / "app" / "agent" / "policy.yaml"


def engine():
    return PolicyEngine(POLICY)


def test_forbidden_tool_is_denied():
    d = engine().check(tool="merge_pr", stage="fixing", actor_role="requester", counters=RunCounters())
    assert d.verdict == "deny"


def test_tool_outside_stage_is_denied_with_alternatives():
    d = engine().check(tool="open_pr", stage="intake", actor_role="requester", counters=RunCounters())
    assert d.verdict == "deny" and "Available" in d.reason


def test_always_tools_available_everywhere():
    for stage in ("intake", "investigating", "product", "validating"):
        assert "ask_user" in engine().tools_for_stage(stage)
        assert "escalate" in engine().tools_for_stage(stage)


def test_step_budget_exhausted():
    c = RunCounters(steps=99)
    d = engine().check(tool="query_logs", stage="investigating", actor_role="requester", counters=c)
    assert d.verdict == "deny" and "budget" in d.reason.lower()


def test_one_question_per_turn():
    c = RunCounters(questions_this_turn=1)
    assert engine().check(tool="ask_user", stage="intake", actor_role="requester", counters=c).verdict == "deny"


def test_cost_budget_only_allows_escalation():
    e = engine()
    assert e.check(tool="query_logs", stage="investigating", actor_role="requester",
                   counters=RunCounters(), case_cost_usd=99).verdict == "deny"
    assert e.check(tool="escalate", stage="investigating", actor_role="requester",
                   counters=RunCounters(), case_cost_usd=99).verdict == "allow"
