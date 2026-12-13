"""Safe, read-mostly access to the CollectX sandbox ("production" for the demo).

Everything the investigation and fix tools touch goes through this module, so the
guard rails live in one place:

- paths are resolved inside the sandbox root; ``..``, absolute paths and symlinks out are refused;
- ``SEEDED_ISSUES.md`` (the reviewers' answer key) and runtime data are invisible;
- the database is opened read-only *and* through an SQLite authorizer that allows reads only and
  turns every read of a masked column into NULL, so aliases or expressions cannot leak PII;
- code changes are only ever applied to a temporary copy, where the test suite runs.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from ..config import get_settings

IST = ZoneInfo("Asia/Kolkata")
HIDDEN_FILES = {"SEEDED_ISSUES.md"}
HIDDEN_DIRS = {"data", "logs", "__pycache__", ".pytest_cache", ".ruff_cache"}
TEXT_SUFFIXES = {".py", ".yaml", ".yml", ".jsonl", ".json", ".md", ".txt", ".toml", ".cfg", ".ini"}


class SandboxError(ValueError):
    """A refused request (bad path, unsafe SQL...). The message is safe to show the model."""


def root() -> Path:
    return Path(get_settings().sandbox_dir).resolve()


# --------------------------------------------------------------------------- files
def safe_path(rel: str, *, must_exist: bool = True) -> Path:
    rel = (rel or "").strip().replace("\\", "/")
    while rel.startswith("./"):
        rel = rel[2:]
    if rel.startswith("sandbox/collectx/"):
        rel = rel[len("sandbox/collectx/"):]
    if not rel or rel.startswith("/") or re.match(r"^[a-zA-Z]:", rel):
        raise SandboxError("Use a path relative to the sandbox root, e.g. collectx/dashboard.py")
    p = (root() / rel).resolve()
    if root() not in p.parents and p != root():
        raise SandboxError("Path is outside the sandbox")
    parts = set(p.relative_to(root()).parts)
    if p.name in HIDDEN_FILES or parts & HIDDEN_DIRS:
        raise SandboxError(f"'{rel}' is not available to the agent")
    if must_exist and not p.is_file():
        raise SandboxError(f"No such file in the sandbox: {rel}")
    return p


def visible_files() -> list[Path]:
    out = []
    for p in sorted(root().rglob("*")):
        if not p.is_file() or p.suffix not in TEXT_SUFFIXES:
            continue
        rel = p.relative_to(root())
        if p.name in HIDDEN_FILES or set(rel.parts) & HIDDEN_DIRS:
            continue
        out.append(p)
    return out


def rel(p: Path) -> str:
    return p.relative_to(root()).as_posix()


def read_lines(path: str, start: int = 1, end: int | None = None) -> dict[str, Any]:
    p = safe_path(path)
    lines = p.read_text(encoding="utf-8").splitlines()
    start = max(1, start)
    end = min(len(lines), end or len(lines), start + 399)
    body = "\n".join(f"{i:4d}  {lines[i - 1]}" for i in range(start, end + 1))
    return {"path": rel(p), "total_lines": len(lines), "start": start, "end": end, "content": body}


def search_code(pattern: str, *, glob: str = "", regex: bool = False, max_hits: int = 40) -> dict[str, Any]:
    try:
        rx = re.compile(pattern if regex else re.escape(pattern), re.IGNORECASE)
    except re.error as exc:
        raise SandboxError(f"Invalid regex: {exc}") from exc
    hits: list[dict[str, Any]] = []
    files_hit: set[str] = set()
    for p in visible_files():
        r = rel(p)
        if glob and not Path(r).match(glob):
            continue
        for i, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if rx.search(line):
                files_hit.add(r)
                if len(hits) < max_hits:
                    hits.append({"path": r, "line": i, "text": line.strip()[:200]})
    return {"matches": hits, "files": sorted(files_hit), "truncated": len(hits) >= max_hits}


# --------------------------------------------------------------------------- collectx runtime
@lru_cache
def _collectx():
    """Import the sandbox package in-process (it builds its replica DB and log on first import)."""
    sd = str(root())
    if sd not in sys.path:
        sys.path.insert(0, sd)
    import collectx.api as api  # noqa: PLC0415
    import collectx.core as core  # noqa: PLC0415

    return api, core


def api_client():
    from fastapi.testclient import TestClient

    api, _ = _collectx()
    return TestClient(api.app)


def db_path() -> Path:
    _, core = _collectx()
    return Path(core.DB_PATH)


def log_path() -> Path:
    _, core = _collectx()
    return Path(core.LOG_PATH)


# --------------------------------------------------------------------------- read-only SQL
_FORBIDDEN_SQL = re.compile(
    r"\b(insert|update|delete|drop|alter|create|replace|attach|detach|pragma|vacuum|reindex|analyze|"
    r"begin|commit|rollback|savepoint|release|load_extension)\b", re.IGNORECASE)


def check_select(sql: str) -> str:
    """Accept exactly one SELECT / WITH statement. The authorizer below is the real fence."""
    s = re.sub(r"--[^\n]*|/\*.*?\*/", " ", sql or "", flags=re.S).strip().rstrip(";").strip()
    if not s:
        raise SandboxError("Empty query")
    if ";" in s:
        raise SandboxError("Only one statement is allowed")
    if not re.match(r"^(select|with)\b", s, re.IGNORECASE):
        raise SandboxError("Only SELECT (or WITH ... SELECT) queries are allowed on the read replica")
    if _FORBIDDEN_SQL.search(s):
        raise SandboxError("The query contains a write or admin keyword; only reads are allowed")
    return s


def query_readonly(sql: str, *, max_rows: int, masked: set[str]) -> dict[str, Any]:
    s = check_select(sql)
    path = db_path()
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, check_same_thread=False)
    masked_hits: set[str] = set()

    def authorizer(action, arg1, arg2, _db, _src):
        if action == sqlite3.SQLITE_READ:
            if arg2 and arg2.lower() in masked:
                masked_hits.add(f"{arg1}.{arg2}")
                return sqlite3.SQLITE_IGNORE  # column reads as NULL
            return sqlite3.SQLITE_OK
        if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE):
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    conn.set_authorizer(authorizer)
    try:
        cur = conn.execute(s)
        cols = [d[0] for d in cur.description or []]
        rows = cur.fetchmany(max_rows + 1)
    except sqlite3.DatabaseError as exc:
        raise SandboxError(f"SQL error: {exc}") from exc
    finally:
        conn.close()
    truncated = len(rows) > max_rows
    rows = rows[:max_rows]
    return {"columns": cols, "rows": [list(r) for r in rows], "row_count": len(rows), "truncated": truncated,
            "masked_columns": sorted(masked_hits)}


def schema() -> dict[str, list[str]]:
    conn = sqlite3.connect(f"file:{db_path().as_posix()}?mode=ro", uri=True)
    try:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        return {t: [c[1] for c in conn.execute(f"PRAGMA table_info({t})")] for t in tables}
    finally:
        conn.close()


# --------------------------------------------------------------------------- logs
def parse_time(value: str) -> datetime:
    """ISO timestamp; a value without offset is read as IST (how users talk about time)."""
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise SandboxError(f"Bad timestamp '{value}', use ISO format like 2026-12-10T17:00") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=IST)
    return dt


def query_logs(*, module: str = "", event: str = "", level: str = "", contains: str = "", since: str = "",
               until: str = "", ist_hours: tuple[int, int] | None = None, limit: int = 20,
               group_by: str = "") -> dict[str, Any]:
    t0 = parse_time(since) if since else None
    t1 = parse_time(until) if until else None
    matched: list[dict[str, Any]] = []
    by_event: dict[str, int] = {}
    groups: dict[str, dict[str, Any]] = {}
    with log_path().open(encoding="utf-8") as fh:
        for line in fh:
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if module and rec.get("module") != module:
                continue
            if event and event not in str(rec.get("event", "")):
                continue
            if level and str(rec.get("level", "")).upper() != level.upper():
                continue
            if contains and contains.lower() not in line.lower():
                continue
            ts = datetime.fromisoformat(rec["ts"])
            if (t0 and ts < t0) or (t1 and ts > t1):
                continue
            local = ts.astimezone(IST)
            if ist_hours and not (ist_hours[0] <= local.hour < ist_hours[1]):
                continue
            rec["ts_ist"] = local.strftime("%Y-%m-%d %H:%M IST")
            matched.append(rec)
            key = f"{rec.get('module')}/{rec.get('event')}"
            by_event[key] = by_event.get(key, 0) + 1
            if group_by:
                g = str(rec.get(group_by, "(none)"))
                agg = groups.setdefault(g, {"count": 0, "connect_ms": []})
                agg["count"] += 1
                if isinstance(rec.get("connect_ms"), int | float):
                    agg["connect_ms"].append(rec["connect_ms"])
    out: dict[str, Any] = {"total_matches": len(matched), "by_event": by_event,
                           "first": matched[0]["ts_ist"] if matched else None,
                           "last": matched[-1]["ts_ist"] if matched else None,
                           "sample": matched[-limit:]}
    if group_by:
        out["groups"] = {
            g: {"count": a["count"], **({"avg_connect_ms": round(sum(a["connect_ms"]) / len(a["connect_ms"]))}
                                       if a["connect_ms"] else {})}
            for g, a in sorted(groups.items(), key=lambda kv: -kv[1]["count"])
        }
    return out


# --------------------------------------------------------------------------- config
def config_files() -> list[str]:
    return sorted(p.name for p in (root() / "config").glob("*.yaml"))


def config_history(file: str = "", *, days: int | None = None) -> list[dict[str, Any]]:
    out = []
    since = datetime.now(UTC) - timedelta(days=days) if days else None
    for line in (root() / "config" / "history.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        if file and rec.get("file") != file:
            continue
        if since and datetime.fromisoformat(rec["ts"]) < since:
            continue
        out.append(rec)
    return out


# --------------------------------------------------------------------------- edits, diffs and tests
@dataclass
class Edit:
    path: str
    search: str
    replace: str


def _apply_one(text: str, e: Edit) -> str:
    if e.search == "":
        return e.replace
    n = text.count(e.search)
    if n == 0:
        raise SandboxError(f"{e.path}: the search text was not found. Copy it exactly from read_file "
                           "(without the line-number prefix).")
    if n > 1:
        raise SandboxError(f"{e.path}: the search text appears {n} times; include more surrounding lines.")
    return text.replace(e.search, e.replace, 1)


def plan_edits(edits: list[Edit]) -> dict[str, tuple[str | None, str]]:
    """Validate edits against the pristine sandbox; returns {path: (old_text_or_None, new_text)}."""
    files: dict[str, tuple[str | None, str]] = {}
    for e in edits:
        p = safe_path(e.path, must_exist=False)
        r = rel(p)
        if r.startswith("config/"):
            raise SandboxError("Config files are not changed through code fixes. A config change needs an "
                               "owner's approval; report it instead.")
        if r in files:
            old, cur = files[r]
        elif p.exists():
            old = p.read_text(encoding="utf-8")
            cur = old
        else:
            if e.search:
                raise SandboxError(f"{r} does not exist; to create a new file use an empty search text.")
            old, cur = None, ""
        if e.search == "" and old is not None and r not in files:
            raise SandboxError(f"{r} already exists; an empty search text only creates new files.")
        files[r] = (old, _apply_one(cur, e))
    for r, (old, new) in files.items():
        if old == new:
            raise SandboxError(f"{r}: the edit changes nothing")
        if r.startswith("tests/") and old is not None:
            lost = _lost_lines(old, new)
            if lost:
                raise SandboxError(f"{r}: existing tests may be extended but never weakened or removed; this edit "
                                   f"changes or drops {lost!r}. Keep every original line as it is and only add "
                                   "new lines (for a new test, append it after the existing ones).")
    return files


def _lost_lines(old: str, new: str) -> str | None:
    """The first non-blank line of ``old`` that is missing from ``new`` (in order), or None if ``new`` only adds.

    Compares lines, ignoring trailing whitespace, so appending a test or adding a parametrize case passes however the
    model chose its search/replace anchor, while changing or deleting any existing line is still caught."""
    want = [ln.rstrip() for ln in old.splitlines() if ln.strip()]
    have = iter(ln.rstrip() for ln in new.splitlines())
    for ln in want:
        if not any(h == ln for h in have):
            return ln.strip()
    return None


def unified_diff(files: dict[str, tuple[str | None, str]]) -> str:
    chunks = []
    for r, (old, new) in files.items():
        a = (old or "").splitlines(keepends=True)
        b = new.splitlines(keepends=True)
        chunks.append("".join(difflib.unified_diff(
            a, b, fromfile=f"a/sandbox/collectx/{r}" if old is not None else "/dev/null",
            tofile=f"b/sandbox/collectx/{r}", n=3)))
    return "\n".join(c if c.endswith("\n") else c + "\n" for c in chunks)


def run_tests(files: dict[str, tuple[str | None, str]], *, timeout_s: int | None = None) -> dict[str, Any]:
    """Copy the sandbox to a temp dir, apply the change, run pytest there. Never touches the real tree."""
    timeout_s = timeout_s or get_settings().sandbox_test_timeout_s
    tmp = Path(tempfile.mkdtemp(prefix="credresolve-fix-"))
    try:
        work = tmp / "collectx"
        shutil.copytree(root(), work, ignore=shutil.ignore_patterns(*HIDDEN_DIRS, *HIDDEN_FILES))
        (work / "data").mkdir(exist_ok=True)
        (work / "logs").mkdir(exist_ok=True)
        for r, (_, new) in files.items():
            dst = work / r
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(new, encoding="utf-8")
        env = {**os.environ, "COLLECTX_DB": str(work / "data" / "collectx.db"),
               "COLLECTX_LOG": str(work / "logs" / "collectx.log"), "PYTHONDONTWRITEBYTECODE": "1"}
        cmd = [sys.executable, "-m", "pytest", "-q", "--no-header", "-p", "no:cacheprovider", "tests"]
        started = datetime.now(UTC)
        try:
            proc = subprocess.run(cmd, cwd=work, env=env, capture_output=True, text=True, timeout=timeout_s)
            output = (proc.stdout + ("\n" + proc.stderr if proc.stderr.strip() else "")).strip()
            passed = proc.returncode == 0
            code = proc.returncode
        except subprocess.TimeoutExpired as exc:
            output = f"Timed out after {timeout_s}s\n{(exc.stdout or '')[-2000:]}"
            passed, code = False, -1
        secs = (datetime.now(UTC) - started).total_seconds()
        m = re.search(r"(\d+) passed", output)
        f = re.search(r"(\d+) failed", output)
        e = re.search(r"(\d+) error", output)
        return {"passed": passed, "exit_code": code, "command": "python -m pytest -q tests",
                "duration_s": round(secs, 2), "tests_passed": int(m.group(1)) if m else 0,
                "tests_failed": int(f.group(1)) if f else 0, "errors": int(e.group(1)) if e else 0,
                "output": output[-6000:]}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def failure_digest(output: str, limit: int = 1500) -> str:
    """The useful part of a pytest failure for the model: FAILED lines and assertion context."""
    keep = [ln for ln in output.splitlines()
            if ln.startswith(("FAILED", "ERROR", "E ", ">")) or "assert" in ln or "Error" in ln]
    text = "\n".join(keep) or output
    return text[-limit:]


def failed_tests(output: str) -> list[str]:
    """Names of failing tests from pytest's short summary, e.g. test_emi.py::test_x[1000-3]."""
    out = []
    for ln in output.splitlines():
        if ln.startswith(("FAILED ", "ERROR ")):
            name = ln.split(" ", 1)[1].split(" - ", 1)[0].strip()
            out.append(name.removeprefix("tests/"))
    return out
