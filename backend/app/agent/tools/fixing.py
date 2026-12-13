"""Fix loop tools: propose a change, test it in a throwaway copy of the sandbox, open a PR.

Rules enforced here in code, not left to the model:
- edits are search/replace on sandbox files only; config files are never "fixed" through code, and existing
  tests may be extended but never weakened;
- every attempt is a ``fix_attempts`` row with its diff and test output;
- at most ``budgets.max_fix_attempts`` attempts (policy.yaml); when the last one fails the case is escalated
  to an engineer with a full report, automatically;
- a PR can only be opened from an attempt whose tests passed, and is never merged by the agent.
"""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field
from sqlalchemy import select

from ... import sandbox
from ...config import get_settings
from ...core import audit, faults
from ...integrations import github
from ...models import CaseFact, Evidence, FixAttempt, Hypothesis
from .. import actions
from ..policy import get_policy
from .registry import ToolContext, ToolError, tool

LOCAL_PATCH_NOTE = ("No GitHub token: saved a local patch, which is the normal hand-off on this server (engineering "
                    "reviews it from the case). The case is in tracking: tell the requester, and don't escalate just "
                    "because no hosted PR exists.")


def max_attempts() -> int:
    return int(get_policy().budgets.get("max_fix_attempts", 3))


def attempts(ctx: ToolContext) -> list[FixAttempt]:
    return list(ctx.db.execute(select(FixAttempt).where(FixAttempt.case_id == ctx.case.id)
                               .order_by(FixAttempt.attempt_no)).scalars())


def attempt_payload(f: FixAttempt) -> dict:
    return {"id": f.id, "attempt_no": f.attempt_no, "status": f.status, "test_passed": f.test_passed,
            "pr_url": f.pr_url, "branch": f.branch}


def _edits_of(f: FixAttempt) -> list[sandbox.Edit]:
    return [sandbox.Edit(e["path"], e["search"], e["replace"]) for e in f.edits]


class EditSpec(BaseModel):
    path: str = Field(min_length=3, max_length=200, description="Sandbox-relative path, e.g. collectx/emi.py")
    search: str = Field(max_length=6000, description="Exact text to replace (copied from read_file without line "
                                                     "numbers). Empty only when creating a new file.")
    replace: str = Field(max_length=12000, description="Replacement text.")


class ProposeFixArgs(BaseModel):
    summary: str = Field(min_length=10, max_length=600, description="What the change does and why it fixes the "
                                                                     "root cause.")
    edits: list[EditSpec] = Field(min_length=1, max_length=8)
    hypothesis_id: int | None = Field(default=None, description="The confirmed hypothesis this fix addresses.")


@tool("propose_fix", """
Propose a code change as exact search/replace edits on sandbox files. Each attempt is checked against the
pristine code and recorded with its diff; run_tests must follow. Adding a regression test is encouraged (append
to a test file or create a new one); weakening existing tests is refused. Limited attempts per case.
""", "fixing", ProposeFixArgs)
def propose_fix(ctx: ToolContext, a: ProposeFixArgs) -> dict:
    prev = attempts(ctx)
    limit = max_attempts()
    if len(prev) >= limit:
        raise ToolError(f"The limit of {limit} fix attempts is reached. Escalate to an engineer with a report.")
    if prev and prev[-1].status == "draft":
        raise ToolError(f"Attempt {prev[-1].attempt_no} has not been tested yet. Call run_tests first.")
    if any(p.status in ("pr_open", "pr_local") for p in prev):
        raise ToolError("A pull request is already open for this case. Wait for review instead of new attempts.")
    if a.hypothesis_id is not None:
        h = ctx.db.get(Hypothesis, a.hypothesis_id)
        if not h or h.case_id != ctx.case.id:
            raise ToolError(f"No hypothesis {a.hypothesis_id} on this case")
    edits = [sandbox.Edit(e.path, e.search, e.replace) for e in a.edits]
    try:
        files = sandbox.plan_edits(edits)
    except sandbox.SandboxError as exc:
        raise ToolError(str(exc)) from exc
    diff = sandbox.unified_diff(files)
    f = FixAttempt(case_id=ctx.case.id, hypothesis_id=a.hypothesis_id, attempt_no=len(prev) + 1,
                   edits=[{"path": sandbox.rel(sandbox.safe_path(e.path, must_exist=False)), "search": e.search,
                           "replace": e.replace, "summary": a.summary} for e in edits],
                   diff=diff, status="draft")
    ctx.db.add(f)
    ctx.db.flush()
    audit.record(ctx.db, action="fix.proposed", actor_type="agent", case_id=ctx.case.id,
                 payload={"attempt": f.attempt_no, "files": sorted(files)})
    ctx.emit("fix_attempt", attempt_payload(f))
    added = sum(1 for ln in diff.splitlines() if ln.startswith("+") and not ln.startswith("+++"))
    removed = sum(1 for ln in diff.splitlines() if ln.startswith("-") and not ln.startswith("---"))
    return {"attempt_id": f.id, "attempt_no": f.attempt_no, "attempts_left_after_this": limit - f.attempt_no,
            "files": sorted(files), "diff_stat": f"+{added} -{removed}", "next": "run_tests"}


class RunTestsArgs(BaseModel):
    attempt_id: int | None = Field(default=None, description="Defaults to the latest untested attempt.")


def _fix_report(ctx: ToolContext, rows: list[FixAttempt]) -> str:
    root = ctx.db.execute(select(CaseFact).where(CaseFact.case_id == ctx.case.id, CaseFact.key == "root_cause",
                                                 CaseFact.status == "active")).scalar_one_or_none()
    lines = [f"I tried {len(rows)} fixes and none passed the test suite, so I've stopped and handed this to "
             "an engineer.", ""]
    if root:
        lines += [f"**Root cause (confirmed):** {root.value}", ""]
    lines.append("**Attempts:**")
    for f in rows:
        summ = f.edits[0].get("summary", "") if f.edits else ""
        failed = sandbox.failed_tests(f.test_output)
        shown = ", ".join(f"`{t}`" for t in failed[:2]) + (f" and {len(failed) - 2} more" if len(failed) > 2 else "")
        lines.append(f"{f.attempt_no}. {summ.rstrip('.')}. Tests {'passed' if f.test_passed else 'failed'}"
                     + (f": {shown}" if not f.test_passed and failed else "") + ".")
    lines += ["", "Every diff and the full test output are in the Investigation tab. Nothing was changed in "
                  "production and no pull request was opened."]
    return "\n".join(lines)


@tool("run_tests", """
Run the CollectX test suite against a fix attempt, in a temporary copy of the sandbox (the real code is never
modified). Returns pass/fail with the failing assertions. If the last allowed attempt fails, the case is
escalated to an engineer automatically with a full report.
""", "fixing", RunTestsArgs)
def run_tests(ctx: ToolContext, a: RunTestsArgs) -> dict:
    rows = attempts(ctx)
    if a.attempt_id is not None:
        f = next((r for r in rows if r.id == a.attempt_id), None)
        if not f:
            raise ToolError(f"No fix attempt {a.attempt_id} on this case")
    else:
        f = next((r for r in reversed(rows) if r.status == "draft"), None)
        if not f:
            raise ToolError("There is no untested fix attempt. Call propose_fix first.")
    if f.status != "draft":
        raise ToolError(f"Attempt {f.attempt_no} was already tested ({f.status}). Propose a new attempt.")
    try:
        files = sandbox.plan_edits(_edits_of(f))
    except sandbox.SandboxError as exc:  # the sandbox changed underneath the attempt
        raise ToolError(str(exc)) from exc
    res = sandbox.run_tests(files)
    if faults.is_enabled(ctx.db, "force_test_failure"):
        res = {**res, "passed": False, "exit_code": 1, "tests_failed": max(1, res["tests_failed"]),
               "output": res["output"] + "\nFAILED tests/test_injected.py::test_forced_failure - AssertionError: "
                                         "forced failure (fault flag force_test_failure)"}
    f.test_command = res["command"]
    f.test_passed = res["passed"]
    f.test_output = res["output"]
    f.status = "tested" if res["passed"] else "failed"
    ctx.db.flush()
    audit.record(ctx.db, action="fix.tested", actor_type="agent", case_id=ctx.case.id,
                 payload={"attempt": f.attempt_no, "passed": res["passed"], "failed": res["tests_failed"]})
    ctx.emit("fix_attempt", attempt_payload(f))
    out = {"attempt_no": f.attempt_no, "passed": res["passed"], "tests_passed": res["tests_passed"],
           "tests_failed": res["tests_failed"], "duration_s": res["duration_s"]}
    if res["passed"]:
        out["next"] = "open_pr"
        return out
    out["failures"] = sandbox.failure_digest(res["output"])
    left = max_attempts() - f.attempt_no
    out["attempts_left"] = left
    if left <= 0:
        report = _fix_report(ctx, attempts(ctx))
        actions.escalate(ctx.db, ctx.case, reason=f"{f.attempt_no} fix attempts failed tests", to_role="engineer",
                         message=report, source="system", emit=ctx.emit)
        ctx.end_turn = "escalated"
        out["escalated"] = "Attempt limit reached; the case was escalated to an engineer with a full report."
    else:
        out["next"] = ("Read the failure, revise the hypothesis if needed, and propose a different fix "
                       f"({left} attempt(s) left).")
    return out


class OpenPrArgs(BaseModel):
    title: str = Field(min_length=10, max_length=120, description="PR title, e.g. 'Fix: dashboard excludes "
                                                                   "reversals and uses IST day'")
    description: str = Field(min_length=20, max_length=3000,
                             description="What was wrong, the evidence, what the change does, how it was tested.")
    attempt_id: int | None = Field(default=None, description="Defaults to the latest attempt whose tests passed.")


def _pr_body(ctx: ToolContext, f: FixAttempt, description: str) -> str:
    hyp = ctx.db.get(Hypothesis, f.hypothesis_id) if f.hypothesis_id else None
    ev_ids = (hyp.evidence_for if hyp else []) or []
    ev = list(ctx.db.execute(select(Evidence).where(Evidence.id.in_(ev_ids or [0]))).scalars())
    lines = [description.strip(), "", f"**Case:** {ctx.case.key} - {ctx.case.title}",
             f"**Requested by:** {ctx.case.requester.name} ({ctx.case.requester.team})"]
    if hyp:
        lines += ["", f"**Confirmed hypothesis:** {hyp.statement}"]
    if ev:
        lines += ["", "**Evidence**"] + [f"- #{e.id} `{e.tool}`: {e.summary}" for e in ev]
    lines += ["", f"**Tests:** `{f.test_command}` passed in a clean copy of the sandbox "
                  f"(attempt {f.attempt_no} of {max_attempts()}).", "",
              "_Opened by the CredResolve agent. Needs human review; the agent never merges._"]
    return "\n".join(lines)


@tool("open_pr", """
Open a pull request for a fix attempt whose tests passed: a new branch from main with only the changed sandbox
files, and a description with the investigation summary and evidence. If GitHub is not configured, the change is
saved as a local patch instead (and you must say so). Moves the case to tracking.
""", "fixing", OpenPrArgs)
def open_pr(ctx: ToolContext, a: OpenPrArgs) -> dict:
    rows = attempts(ctx)
    if any(r.status in ("pr_open", "pr_local") for r in rows):
        raise ToolError("A pull request (or local patch) already exists for this case.")
    if a.attempt_id is not None:
        f = next((r for r in rows if r.id == a.attempt_id), None)
    else:
        f = next((r for r in reversed(rows) if r.test_passed), None)
    if not f:
        raise ToolError("No fix attempt has passed the tests yet. A PR needs a passing attempt.")
    if not f.test_passed:
        raise ToolError(f"Attempt {f.attempt_no} did not pass the tests; it cannot become a PR.")
    files = sandbox.plan_edits(_edits_of(f))
    body = _pr_body(ctx, f, a.description)
    branch = f"credresolve/{ctx.case.key.lower()}-fix-{f.attempt_no}"
    s = get_settings()
    if github.configured():
        try:
            pr = github.open_pull_request(
                branch=branch, title=a.title, body=body,
                message=f"{a.title}\n\nCase {ctx.case.key}. Tests: {f.test_command} passed.",
                files={f"sandbox/collectx/{r}": new for r, (_, new) in files.items()})
        except github.GitHubError as exc:
            raise ToolError(f"GitHub refused the pull request: {exc}. You may retry once or escalate.") from exc
        f.status, f.pr_url, f.branch = "pr_open", pr.url, branch
        where = f"[PR #{pr.number}]({pr.url})"
    else:
        patches = Path(s.patches_dir)
        patches.mkdir(parents=True, exist_ok=True)
        path = patches / f"{ctx.case.key}-attempt{f.attempt_no}.patch"
        path.write_text(f"# {a.title}\n# {datetime.now(UTC).isoformat()}\n{f.diff}", encoding="utf-8")
        f.status, f.branch = "pr_local", branch
        where = f"a local patch (`{path.name}`): GitHub is not configured on this server, so no PR was opened"
    ctx.case.stage = "tracking"
    ctx.db.flush()
    actions.post_message(ctx.db, ctx.case, f"I opened {where} with the fix. An engineer reviews and merges it; I "
                                           "never merge changes myself.", emit=ctx.emit,
                         meta={"kind": "pr", "attempt_id": f.id, "attempt_no": f.attempt_no, "pr_url": f.pr_url,
                               "branch": branch, "title": a.title, "local": not f.pr_url,
                               "files": sorted(files)})
    actions.notify_role(ctx.db, ctx.case, "engineer", kind="review",
                        title=f"{ctx.case.key}: fix ready for review", body=a.title)
    audit.record(ctx.db, action="fix.pr_opened" if f.pr_url else "fix.patch_saved", actor_type="agent",
                 case_id=ctx.case.id, payload={"attempt": f.attempt_no, "url": f.pr_url, "branch": branch})
    ctx.emit("fix_attempt", attempt_payload(f))
    ctx.emit("case.updated", actions.case_payload(ctx.case))
    return {"status": f.status, "pr_url": f.pr_url or None, "branch": branch, "stage": ctx.case.stage,
            "note": None if f.pr_url else LOCAL_PATCH_NOTE}
