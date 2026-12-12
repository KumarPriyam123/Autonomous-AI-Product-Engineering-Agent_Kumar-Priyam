"""Investigation tools: read-only views of the CollectX sandbox, business rules and hypotheses.

Every tool here that looks at the system stores an ``evidence`` row (input, raw output,
one-line summary) and returns its ``evidence_id``, so hypotheses, classifications and
the final report can cite exactly what was seen.
"""
from __future__ import annotations

from typing import Literal
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from ... import sandbox
from ...core import audit
from ...knowledge import search as ksearch
from ...models import Evidence, Hypothesis
from .. import actions, lifecycle
from ..policy import get_policy
from .registry import ToolContext, ToolError, tool


def _guard(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except sandbox.SandboxError as exc:
        raise ToolError(str(exc)) from exc


# --------------------------------------------------------------------------- logs
class QueryLogsArgs(BaseModel):
    module: Literal["", "dashboard", "dialer", "payments", "whatsapp", "reports", "emi"] = ""
    event: str = Field(default="", max_length=80, description="Event name or part of it, e.g. call.blocked")
    level: Literal["", "INFO", "WARN", "ERROR"] = ""
    contains: str = Field(default="", max_length=120, description="Free-text filter on the raw line.")
    since: str = Field(default="", description="ISO time; without offset it is read as IST. e.g. 2026-12-10T00:00")
    until: str = Field(default="", description="ISO time; without offset it is read as IST.")
    ist_hour_from: int | None = Field(default=None, ge=0, le=23, description="Keep only lines at/after this IST hour.")
    ist_hour_to: int | None = Field(default=None, ge=1, le=24, description="Keep only lines before this IST hour.")
    group_by: str = Field(default="", max_length=40, description="Field to aggregate by, e.g. carrier, code.")
    limit: int = Field(default=15, ge=1, le=50, description="How many matching lines to return (latest first).")


@tool("query_logs", """
Search CollectX's structured JSON logs (production stand-in). Filter by module, event, level, text, time range or
IST hour window; optionally aggregate by a field (e.g. carrier). Returns counts plus the latest matching lines.
""", "investigation", QueryLogsArgs, records_evidence=True)
def query_logs(ctx: ToolContext, a: QueryLogsArgs) -> dict:
    hours = None
    if a.ist_hour_from is not None or a.ist_hour_to is not None:
        hours = (a.ist_hour_from or 0, a.ist_hour_to or 24)
    res = _guard(sandbox.query_logs, module=a.module, event=a.event, level=a.level, contains=a.contains,
                 since=a.since, until=a.until, ist_hours=hours, limit=a.limit, group_by=a.group_by)
    filt = ", ".join(f"{k}={v}" for k, v in a.model_dump().items() if v not in ("", None) and k != "limit")
    top = ", ".join(f"{k} x{v}" for k, v in sorted(res["by_event"].items(), key=lambda kv: -kv[1])[:3])
    res["summary"] = (f"Logs [{filt or 'all'}]: {res['total_matches']} lines"
                      + (f" ({top})" if top else "") + (f", {res['first']} to {res['last']}" if res["first"] else ""))
    if res.get("groups"):
        res["summary"] += "; by " + a.group_by + ": " + ", ".join(
            f"{g} {v['count']}" + (f" (avg {v['avg_connect_ms']} ms)" if "avg_connect_ms" in v else "")
            for g, v in list(res["groups"].items())[:4])
    return res


# --------------------------------------------------------------------------- database
class QueryDbArgs(BaseModel):
    sql: str = Field(default="", max_length=2000,
                     description="One SELECT (or WITH ... SELECT) on the read replica (SQLite dialect). "
                                 "Times in payments.paid_at etc. are stored in UTC.")
    purpose: str = Field(default="", max_length=200, description="What this query should show.")
    show_schema: bool = Field(default=False, description="Return the tables and columns instead of running sql.")


@tool("query_db_readonly", """
Run one read-only SELECT on CollectX's read replica. Writes, PRAGMA, ATTACH and multiple statements are refused;
rows are capped and personal columns (phone, names, email, PAN) read as NULL. Set show_schema to see the tables.
""", "investigation", QueryDbArgs, records_evidence=True)
def query_db_readonly(ctx: ToolContext, a: QueryDbArgs) -> dict:
    if a.show_schema or not a.sql.strip():
        sch = _guard(sandbox.schema)
        return {"schema": sch, "summary": f"Replica schema: {', '.join(sch)}"}
    rule = get_policy().tool_rule("query_db_readonly")
    max_rows = int(rule.get("max_rows", 200))
    masked = {c.lower() for c in rule.get("masked_columns", [])}
    try:
        res = sandbox.query_readonly(a.sql, max_rows=max_rows, masked=masked)
    except sandbox.SandboxError as exc:
        msg = str(exc)
        if "no such" in msg:
            msg += f". Schema: {sandbox.schema()}"
        raise ToolError(msg) from exc
    preview = "; ".join(", ".join(f"{c}={v}" for c, v in zip(res["columns"], r, strict=False))
                        for r in res["rows"][:3])
    res["summary"] = (f"SQL{' (' + a.purpose + ')' if a.purpose else ''}: {res['row_count']} row(s)"
                      + (f": {preview}" if preview else "") + (" ..." if res["row_count"] > 3 else ""))[:500]
    if res["masked_columns"]:
        res["note"] = f"Masked by policy (read as NULL): {', '.join(res['masked_columns'])}"
    return res


# --------------------------------------------------------------------------- API
class CallApiArgs(BaseModel):
    path: str = Field(min_length=5, max_length=300,
                      description="GET path with query string, e.g. /api/dashboard/summary?date=2026-12-10. "
                                  "Endpoints: /api/dashboard/summary, /api/dashboard/leaderboard, /api/ledger/daily "
                                  "(date=YYYY-MM-DD); /api/dialer/can-call (at=ISO with offset); "
                                  "/api/whatsapp/status (date); /api/emi/schedule (total, n); /api/health.")

    @field_validator("path")
    @classmethod
    def _api_only(cls, v: str) -> str:
        if not v.startswith("/api/") or urlsplit(v).netloc:
            raise ValueError("path must start with /api/ (the CollectX read-only API)")
        return v


@tool("call_api_readonly", """
Call CollectX's read-only HTTP API (GET only) and get the JSON response. Use it to reproduce what users see and to
compare a screen with its source of truth (e.g. dashboard vs ledger for the same date).
""", "investigation", CallApiArgs, records_evidence=True)
def call_api_readonly(ctx: ToolContext, a: CallApiArgs) -> dict:
    r = sandbox.api_client().get(a.path)
    try:
        body = r.json()
    except ValueError:
        body = r.text[:2000]
    flat = body if isinstance(body, dict) else {"value": body}
    keys = ", ".join(f"{k}={v}" for k, v in list(flat.items())[:6] if not isinstance(v, dict | list))
    return {"status_code": r.status_code, "response": body,
            "summary": f"GET {a.path} -> {r.status_code}" + (f": {keys}" if keys else "")}


# --------------------------------------------------------------------------- code
class SearchCodeArgs(BaseModel):
    pattern: str = Field(min_length=2, max_length=200, description="Text (or regex if regex=true) to find.")
    glob: str = Field(default="", max_length=80, description="Optional path filter, e.g. collectx/*.py or tests/*")
    regex: bool = False


@tool("search_code", """
Search the CollectX source, tests and config (sandbox only) for a string or regex. Returns file:line matches.
""", "investigation", SearchCodeArgs, records_evidence=True)
def search_code(ctx: ToolContext, a: SearchCodeArgs) -> dict:
    res = _guard(sandbox.search_code, a.pattern, glob=a.glob, regex=a.regex)
    res["summary"] = (f"Code search '{a.pattern}': {len(res['matches'])} match(es) in "
                      f"{', '.join(res['files'][:5]) or 'no files'}")
    return res


class ReadFileArgs(BaseModel):
    path: str = Field(min_length=3, max_length=200, description="Sandbox-relative path, e.g. collectx/emi.py")
    start_line: int = Field(default=1, ge=1)
    end_line: int | None = Field(default=None, ge=1)


@tool("read_file", """
Read a file from the CollectX sandbox (source, tests, config, docs) with line numbers. Use before proposing a fix
so your search text matches exactly.
""", "investigation", ReadFileArgs, records_evidence=True)
def read_file(ctx: ToolContext, a: ReadFileArgs) -> dict:
    res = _guard(sandbox.read_lines, a.path, a.start_line, a.end_line)
    res["summary"] = f"Read {res['path']} lines {res['start']}-{res['end']} of {res['total_lines']}"
    return res


# --------------------------------------------------------------------------- config
class GetConfigArgs(BaseModel):
    file: str = Field(default="", max_length=80, description="Config file name, e.g. calling_hours.yaml. "
                                                            "Empty lists the files.")


@tool("get_config", """
Read a CollectX configuration file (raw text with its comments, plus parsed values). Empty file lists them.
""", "investigation", GetConfigArgs, records_evidence=True)
def get_config(ctx: ToolContext, a: GetConfigArgs) -> dict:
    files = sandbox.config_files()
    if not a.file:
        return {"files": files, "summary": f"Config files: {', '.join(files)}"}
    name = a.file.split("/")[-1]
    if name not in files:
        raise ToolError(f"Unknown config file '{a.file}'. Available: {', '.join(files)}")
    p = _guard(sandbox.safe_path, f"config/{name}")
    raw = p.read_text(encoding="utf-8")
    parsed = yaml.safe_load(raw) or {}
    comments = [ln.lstrip("# ").strip() for ln in raw.splitlines() if ln.strip().startswith("#")]
    vals = ", ".join(f"{k}={v}" for k, v in list(parsed.items())[:6])
    return {"file": name, "raw": raw, "values": parsed, "comments": comments,
            "summary": f"config/{name}: {vals}" + (f" | note: {comments[0]}" if comments else "")}


class ConfigHistoryArgs(BaseModel):
    file: str = Field(default="", max_length=80, description="Filter to one config file; empty = all files.")
    days: int | None = Field(default=None, ge=1, le=3650, description="Only changes in the last N days.")


@tool("get_config_history", """
Read the change history of CollectX configuration: who changed what, when, why, and under which approval.
""", "investigation", ConfigHistoryArgs, records_evidence=True)
def get_config_history(ctx: ToolContext, a: ConfigHistoryArgs) -> dict:
    rows = sandbox.config_history(a.file.split("/")[-1] if a.file else "", days=a.days)
    last = rows[-1] if rows else None
    summary = f"Config history{' for ' + a.file if a.file else ''}: {len(rows)} change(s)"
    if last:
        summary += (f"; latest {last['ts'][:10]} by {last['changed_by']}: {last['change']} "
                    f"({last.get('reason', '')}{', approval ' + last['approval'] if last.get('approval') else ''})")
    return {"changes": rows, "summary": summary[:500]}


# --------------------------------------------------------------------------- business rules
class BusinessRuleArgs(BaseModel):
    topic: str = Field(min_length=3, max_length=200, description="e.g. 'calling hours', 'dashboard collected amount'")


@tool("get_business_rule", """
Look up the current, authoritative business or compliance rule for a topic. Returns the governing rule in full
(highest authority, currently in force) and lists outdated or weaker sources that must not override it.
""", "knowledge", BusinessRuleArgs, records_evidence=True)
def get_business_rule(ctx: ToolContext, a: BusinessRuleArgs) -> dict:
    current, others = ksearch.current_rule(ctx.db, a.topic)
    if not current:
        return {"rule": None, "related": [h.brief(300) for h in others[:4]],
                "summary": f"No current business rule found for '{a.topic}'"}
    it = current.item
    return {
        "rule": {"id": it.id, "title": it.title, "authority": it.authority, "source": it.source,
                 "effective_from": it.effective_from.date().isoformat() if it.effective_from else None,
                 "body": it.body},
        "do_not_use": [h.brief(200) for h in others if h.outdated][:3],
        "related": [h.brief(200) for h in others if not h.outdated][:3],
        "summary": f"Rule #{it.id} '{it.title}' (authority {it.authority}, in force"
                   f"{' since ' + it.effective_from.date().isoformat() if it.effective_from else ''})"
                   + (f"; {sum(h.outdated for h in others)} outdated source(s) ignored"
                      if any(h.outdated for h in others) else ""),
    }


# --------------------------------------------------------------------------- hypotheses
def _check_evidence(ctx: ToolContext, ids: list[int]) -> None:
    if not ids:
        return
    known = set(ctx.db.execute(select(Evidence.id).where(Evidence.case_id == ctx.case.id)).scalars())
    missing = [i for i in ids if i not in known]
    if missing:
        raise ToolError(f"Unknown evidence ids for this case: {missing}. Use the evidence_id values that "
                        "investigation tools returned.")


def hypothesis_payload(h: Hypothesis) -> dict:
    return {"id": h.id, "statement": h.statement, "rank": h.rank, "status": h.status,
            "evidence_for": h.evidence_for, "evidence_against": h.evidence_against, "notes": h.notes}


class AddHypothesisArgs(BaseModel):
    statement: str = Field(min_length=10, max_length=500, description="A testable explanation of the symptom.")
    rank: int = Field(default=1, ge=1, le=10, description="1 = most likely.")
    test_plan: str = Field(default="", max_length=400, description="The cheapest decisive check for it.")
    evidence_for: list[int] = Field(default_factory=list)


@tool("add_hypothesis", """
Record a candidate root cause with its rank and the check that would confirm or reject it. Keep 1-3 competing
hypotheses open; include at least one non-code explanation (config, rule, data, provider) when plausible.
""", "investigation", AddHypothesisArgs)
def add_hypothesis(ctx: ToolContext, a: AddHypothesisArgs) -> dict:
    _check_evidence(ctx, a.evidence_for)
    h = Hypothesis(case_id=ctx.case.id, statement=a.statement.strip(), rank=a.rank,
                   evidence_for=list(a.evidence_for), notes=a.test_plan.strip())
    ctx.db.add(h)
    ctx.db.flush()
    audit.record(ctx.db, action="hypothesis.added", actor_type="agent", case_id=ctx.case.id,
                 payload={"id": h.id, "statement": h.statement[:200]})
    ctx.emit("hypothesis", hypothesis_payload(h))
    return {"hypothesis_id": h.id, "status": h.status}


class UpdateHypothesisArgs(BaseModel):
    hypothesis_id: int
    status: Literal["open", "weakened", "confirmed", "rejected"]
    add_evidence_for: list[int] = Field(default_factory=list)
    add_evidence_against: list[int] = Field(default_factory=list)
    notes: str = Field(default="", max_length=600, description="What the evidence showed.")


@tool("update_hypothesis", """
Update a hypothesis with new evidence for or against it and a new status. "confirmed" needs supporting evidence;
"rejected" should cite the evidence against it.
""", "investigation", UpdateHypothesisArgs)
def update_hypothesis(ctx: ToolContext, a: UpdateHypothesisArgs) -> dict:
    h = ctx.db.get(Hypothesis, a.hypothesis_id)
    if not h or h.case_id != ctx.case.id:
        raise ToolError(f"No hypothesis {a.hypothesis_id} on this case")
    _check_evidence(ctx, a.add_evidence_for + a.add_evidence_against)
    ev_for = list(dict.fromkeys([*h.evidence_for, *a.add_evidence_for]))
    ev_against = list(dict.fromkeys([*h.evidence_against, *a.add_evidence_against]))
    if a.status == "confirmed" and not ev_for:
        raise ToolError("A hypothesis can only be confirmed with at least one supporting evidence id.")
    h.evidence_for, h.evidence_against, h.status = ev_for, ev_against, a.status
    if a.notes.strip():
        h.notes = (h.notes + "\n" if h.notes else "") + a.notes.strip()
    ctx.db.flush()
    audit.record(ctx.db, action="hypothesis.updated", actor_type="agent", case_id=ctx.case.id,
                 payload={"id": h.id, "status": h.status})
    ctx.emit("hypothesis", hypothesis_payload(h))
    return {"hypothesis_id": h.id, "status": h.status, "evidence_for": ev_for, "evidence_against": ev_against}


# --------------------------------------------------------------------------- conclusion
# Evidence that shows what the system actually does (as opposed to what a document says it should do)
SYSTEM_EVIDENCE_TOOLS = {"get_config", "get_config_history", "query_logs", "query_db_readonly", "call_api_readonly",
                         "read_file", "search_code"}


class ConcludeArgs(BaseModel):
    outcome: Literal["fix_code", "no_code_change"] = Field(
        description="fix_code: a confirmed code defect, move to fixing. no_code_change: the behaviour is intended "
                    "(rule / config) or operational; explain it, no code change.")
    hypothesis_id: int = Field(description="The confirmed hypothesis this conclusion rests on.")
    root_cause: str = Field(min_length=15, max_length=800, description="The root cause in one or two sentences.")
    message: str = Field(min_length=20, max_length=2500,
                         description="What you tell the requester, in their terms: what you found, the evidence, "
                                     "and what happens next. Markdown allowed.")
    next_steps: list[str] = Field(default_factory=list, max_length=5,
                                  description="Concrete follow-ups (who does what), shown under the finding.")


@tool("conclude_investigation", """
Close the investigation with a root cause backed by a confirmed hypothesis. fix_code moves a bug to the fixing
stage; no_code_change (the case must be classified config first) explains the finding and moves the case to
validation. Posts the finding to the requester.
""", "investigation", ConcludeArgs)
def conclude_investigation(ctx: ToolContext, a: ConcludeArgs) -> dict:
    h = ctx.db.get(Hypothesis, a.hypothesis_id)
    if not h or h.case_id != ctx.case.id:
        raise ToolError(f"No hypothesis {a.hypothesis_id} on this case")
    if h.status != "confirmed":
        raise ToolError(f"Hypothesis {h.id} is '{h.status}'. Confirm it with evidence (update_hypothesis) first.")
    if a.outcome == "fix_code" and ctx.case.type != "bug":
        raise ToolError(f"The case is classified '{ctx.case.type}'. Only a bug goes to fixing; reclassify first "
                        "if the evidence shows a code defect.")
    if a.outcome == "no_code_change" and ctx.case.type == "bug":
        raise ToolError("The case is still classified as a bug. If the behaviour is intended or operational, "
                        "reclassify it (set_classification, trigger 'evidence') before concluding.")
    ev = list(ctx.db.execute(select(Evidence).where(Evidence.id.in_(h.evidence_for or [0]))).scalars())
    if a.outcome == "no_code_change" and not any(e.tool in SYSTEM_EVIDENCE_TOOLS for e in ev):
        raise ToolError("A documented rule says what should happen, not what the system actually does. Before "
                        "concluding 'no code change', back the hypothesis with evidence from the live system "
                        "(get_config / get_config_history / query_logs / query_db_readonly / read_file) and cite it "
                        "in update_hypothesis.")
    actions.record_fact(ctx.db, ctx.case, key="root_cause", value=a.root_cause, confidence=0.9,
                        source_type="evidence", source_ref=f"hypothesis:{h.id}")
    stage_from = ctx.case.stage
    stage_to = "fixing" if a.outcome == "fix_code" else "validating"
    if a.outcome == "fix_code":
        ctx.case.stage = stage_to
    actions.post_message(ctx.db, ctx.case, a.message, emit=ctx.emit, meta={
        "kind": "finding", "outcome": a.outcome, "root_cause": a.root_cause, "hypothesis_id": h.id,
        "evidence": [{"id": e.id, "tool": e.tool, "summary": e.summary} for e in ev],
        "next_steps": a.next_steps, "stage_from": stage_from, "stage_to": stage_to})
    if a.outcome == "no_code_change":  # nothing to build: ask the requester whether the answer resolves it
        if not lifecycle.move_to_validating(ctx.db, ctx.case, emit=ctx.emit, ask=(
                "Does this answer it for you? If the explanation above resolves your problem, mark it **Solved**. "
                "If something still doesn't add up, choose **Not solved** and tell me what, in your own words."),
                reason="No code change is needed: the behaviour comes from the rule and settings in my finding above."):
            ctx.case.stage = stage_to
    audit.record(ctx.db, action="investigation.concluded", actor_type="agent", case_id=ctx.case.id,
                 payload={"outcome": a.outcome, "hypothesis_id": h.id, "root_cause": a.root_cause[:300]})
    ctx.emit("case.updated", actions.case_payload(ctx.case))
    if a.outcome == "no_code_change":
        ctx.end_turn = "concluded"
        return {"stage": ctx.case.stage, "status": "finding posted to the requester; turn ended"}
    return {"stage": ctx.case.stage, "status": "move on: propose_fix, then run_tests, then open_pr"}
