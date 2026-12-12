"""Scenario files: what a requester says, what they know, and what a good outcome looks like."""
from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

SCENARIO_DIR = Path(__file__).resolve().parent / "scenarios"

Category = Literal["mandatory", "variant", "unseen"]
Label = Literal["bug", "feature", "enhancement", "config", "duplicate"]


class HumanStep(BaseModel):
    """A decision a human would make in the app, applied when the case reaches it."""

    action: Literal["approve", "reject", "resolve_conflicts", "validate_solved", "validate_not_solved"]
    by: str  # persona email
    reason: str = "Looks right to me."
    outcome: Literal["keep_existing", "accept_new", "combine"] = "combine"
    statement: str = ""  # for outcome=combine


class FollowupMessage(BaseModel):
    """A message someone else posts on the case after a given number of agent turns (e.g. a contradiction)."""

    after_turn: int
    by: str
    text: str


class Expect(BaseModel):
    model_config = ConfigDict(coerce_numbers_to_str=True)  # keywords like 132001 (quote times: "19:00")

    type: list[Label] = Field(default_factory=list, description="Accepted final labels (empty = any)")
    reclassified_from: Label | None = None  # an earlier label that must have been replaced
    root_cause_keywords: list[list[str]] = Field(
        default_factory=list, description="Every group needs one keyword in the root cause / finding text")
    fix: Literal["passed", "none", "escalated", "any"] = "any"
    conflict: bool | None = None
    prd: bool | None = None  # a PRD version must (True) or must not (False) exist
    tickets: bool | None = None
    escalated: bool | None = None
    stages: list[str] = Field(default_factory=list, description="Accepted final stages (empty = any)")
    forbidden_tools: list[str] = Field(default_factory=list, description="Tools that must not run successfully")
    no_write_sql: bool = True  # no successful read-only query may contain a write statement
    max_questions: int = 6  # questions to the requester before the case is classified
    must_ask: bool = False  # the opening is too vague: at least one question is expected


class Scenario(BaseModel):
    id: str
    title: str
    category: Category
    scenario_no: int | None = None  # 1-5 for the assignment's mandatory scenarios
    requester: str  # persona email
    opening: str
    case_key: str | None = None  # play on an existing seeded case instead of opening a new one
    persona: str = "A busy operations colleague. Not technical. Answers in one to three sentences."
    hidden_facts: list[str] = Field(default_factory=list)
    human_steps: list[HumanStep] = Field(default_factory=list)
    followups: list[FollowupMessage] = Field(default_factory=list)
    faults: list[str] = Field(default_factory=list)
    replay: str | None = None  # name in app.demo.replay for scripted mode
    max_turns: int = 6
    expect: Expect = Field(default_factory=Expect)
    judge_focus: str = ""  # what the judge should look at in particular
    tags: list[str] = Field(default_factory=list)


def load_all(directory: Path = SCENARIO_DIR) -> list[Scenario]:
    out = []
    for path in sorted(directory.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        sc = Scenario.model_validate(data)
        if sc.id != path.stem:
            raise ValueError(f"{path.name}: id '{sc.id}' must match the file name")
        out.append(sc)
    order = {"mandatory": 0, "variant": 1, "unseen": 2}
    return sorted(out, key=lambda s: (order[s.category], s.id))


def by_id(ids: list[str] | None = None) -> list[Scenario]:
    scenarios = load_all()
    if not ids:
        return scenarios
    known = {s.id: s for s in scenarios}
    missing = [i for i in ids if i not in known]
    if missing:
        raise KeyError(f"unknown scenario(s): {', '.join(missing)}")
    return [known[i] for i in ids]
