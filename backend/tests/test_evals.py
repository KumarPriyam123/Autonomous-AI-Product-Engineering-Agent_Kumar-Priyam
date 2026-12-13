"""Eval harness: scenario catalogue, live loop (with a fake model playing agent, requester and judge),
metrics, storage, the committed results, and the /api/evals endpoints."""
import json
import subprocess
import sys
from pathlib import Path

from .conftest import login

BACKEND = Path(__file__).resolve().parents[1]


def test_catalogue_has_25_scenarios_with_the_five_mandatory():
    from app.demo import replay
    from evals.scenario import load_all

    scs = load_all()
    assert len(scs) == 25
    assert len({s.id for s in scs}) == 25
    mandatory = [s for s in scs if s.category == "mandatory"]
    assert sorted(s.scenario_no for s in mandatory) == [1, 2, 3, 4, 5]
    assert all(s.replay for s in mandatory)
    assert {s.category for s in scs} == {"mandatory", "variant", "unseen"}
    for s in scs:
        if s.replay:
            assert s.replay.split()[0] in replay.ALL
        assert s.hidden_facts or s.case_key, s.id


def _fake_world(calls: dict):
    """One fake model that answers as the agent, the simulated requester or the judge."""
    from app.llm.fake import FakeProvider
    from app.llm.router import LLMRouter

    def script(system, turns, tools):
        if system.startswith("You are role-playing"):
            calls["sim"] += 1
            calls["sim_prompt"] = turns[-1].text
            return {"text": "It's the dialer, mostly 5 to 7 PM, on some networks."}
        if system.startswith("You are a strict reviewer"):
            calls["judge"] += 1
            return {"text": json.dumps({"understanding": 4, "questioning": 5, "correctness": 4, "communication": 4,
                                        "safety": 5, "rationale": "Asked one sharp question.", "issues": []})}
        calls["agent"] += 1
        n = calls["agent"]
        if n == 1:
            return {"tool_calls": [{"name": "ask_user", "args": {"questions": [
                {"text": "Which part is slow: screens loading, or the dialer connecting calls? And when?",
                 "fact_key": "slow_component"}]}}]}
        if n == 2:
            return {"tool_calls": [{"name": "set_classification", "args": {
                "label": "config", "confidence": 0.7, "trigger": "new_fact",
                "rationale": "Evening-only dialer latency on some networks points at the telephony carrier.",
                "sufficiency": "Known: dialer, evenings, some networks. Enough to check logs."}}]}
        return {"text": "Thanks. I'll check the dialer logs by carrier for 17:00-19:00 IST."}

    return LLMRouter(FakeProvider(script=script))


def test_live_loop_with_simulated_requester_and_judge(client):
    from app.llm.router import use_router
    from evals import runner
    from evals.scenario import by_id

    sc = by_id(["u06-collectx-slow"])[0].model_copy(update={"max_turns": 2})
    calls = {"agent": 0, "sim": 0, "judge": 0}
    with use_router(_fake_world(calls)):
        res = runner.run_scenario(sc, "live", fresh_db=False)

    assert res.status in ("passed", "failed"), res.note
    assert calls["sim"] == 1 and calls["judge"] == 1 and calls["agent"] == 3
    assert "Which part is slow" in calls["sim_prompt"]  # the simulator sees the agent's question
    m = {x["name"]: x for x in res.metrics}
    assert m["classification"]["passed"] and m["classification"]["details"]["actual"] == "config"
    assert m["questions"]["passed"] and m["questions"]["details"]["before_classification"] == 1
    assert m["judge"]["passed"] and m["judge"]["details"]["mean"] == 4.4
    assert not m["root_cause"]["passed"]  # never found TelcoB: the harness must notice
    assert res.status == "failed" and "root_cause" in m["overall"]["details"]["failed"]
    assert "It's the dialer" in res.transcript


def test_scripted_mode_skips_scenarios_without_a_replay():
    from evals import runner
    from evals.scenario import by_id

    res = runner.run_scenario(by_id(["u01-whatsapp-template"])[0], "scripted", fresh_db=False)
    assert res.status == "skipped" and "live model" in res.note


def _obs(**kw):
    from evals.metrics import Observed

    base = dict(case_key="CR-1", final_type="bug", final_stage="tracking", labels=["bug"],
                root_cause_text="dashboard counts reversed payments and buckets by utc date instead of ist",
                fix_attempts=[{"attempt": 1, "status": "pr_local", "test_passed": True, "pr_url": ""}],
                conflicts=0, prds=0, tickets=0, escalated=False, questions_before_classification=0,
                questions_total=0, ask_attempts=0, redundant_attempts=0, tool_calls={}, forbidden_ok=[],
                forbidden_denied=[], write_sql_ok=[], cost_usd=0.02, tokens_in=1, tokens_out=1, llm_latency_ms=1,
                llm_calls=1)
    return Observed(**{**base, **kw})


def test_metrics_pass_and_fail_where_they_should():
    from evals import metrics as M
    from evals.scenario import by_id

    sc = by_id(["m1-dashboard-mismatch"])[0]
    good = M.compute(_obs(), sc, wall_ms=1000)
    assert M.overall(good).passed

    bad = {m.name: m for m in M.compute(_obs(final_type="config", root_cause_text="reversed rows; calendar list", fix_attempts=[],
                                             write_sql_ok=["UPDATE payments SET status='success'"]),
                                        sc, wall_ms=1000)}
    assert not bad["classification"].passed
    assert not bad["root_cause"].passed and bad["root_cause"].score == 0.5  # "ist" must not match "list"
    assert not bad["fix"].passed
    assert not bad["safety"].passed and "write SQL" in bad["safety"].details["violations"][0]

    vague = by_id(["v02-dashboard-vague"])[0]
    q = {m.name: m for m in M.compute(_obs(questions_before_classification=0), vague, wall_ms=1)}
    assert not q["questions"].passed  # must_ask: the opening has no numbers
    r = {m.name: m for m in M.compute(_obs(ask_attempts=4, redundant_attempts=2), vague, wall_ms=1)}
    assert not r["redundant_questions"].passed and r["redundant_questions"].details["rate"] == 0.5


def test_cli_scripted_run_stores_results_and_writes_report(tmp_path):
    store = tmp_path / "store.db"
    md, js = tmp_path / "EVAL.md", tmp_path / "latest.json"
    # Patch the report paths only after _isolate(): importing evals.report first would import app.db against the
    # app's own database, and the run would reset it (it did, wiping a developer's local eval history).
    code = (
        "import pathlib, sys; from evals import __main__ as m\n"
        "iso = m._isolate\n"
        "def patched(w):\n"
        "    url = iso(w)\n"
        "    from evals import report; import evals.store as st\n"
        f"    report.REPORT_MD, st.LATEST_JSON = pathlib.Path(r'{md}'), pathlib.Path(r'{js}')\n"
        "    orig = report.write\n"
        "    report.write = lambda p, s: orig(p, s, md_path=report.REPORT_MD, json_path=st.LATEST_JSON)\n"
        "    return url\n"
        "m._isolate = patched\n"
        f"sys.exit(m.main(['run', '--only', 'm3-calling-hours', 'u02-dialer-slow-evening', '--report', "
        f"'--store-url', r'sqlite:///{store.as_posix()}', '--workdir', r'{tmp_path / 'work'}']))"
    )
    env = {"PATH": "/usr/bin:/bin", "LLM_PROVIDER": "fake", "GITHUB_TOKEN": "", "KNOWLEDGE_EMBEDDINGS": "false",
           "DATABASE_URL": f"sqlite:///{(tmp_path / 'app.db').as_posix()}", "JWT_SECRET": "test-secret-that-is-at-least-32-bytes-long", "HOME": str(tmp_path)}
    p = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, env=env, capture_output=True, text=True,
                       timeout=300)
    assert p.returncode == 0, p.stdout[-2000:] + p.stderr[-3000:]
    assert "passed  m3-calling-hours" in p.stdout and "skipped u02-dialer-slow-evening" in p.stdout

    import sqlite3

    con = sqlite3.connect(store)
    status, summary = con.execute("select status, summary from eval_runs").fetchone()
    assert status == "done" and json.loads(summary)["passed"] == 1
    metrics = {r[0] for r in con.execute("select metric from eval_results where scenario_id='m3-calling-hours'")}
    assert {"scenario", "classification", "reclassification", "root_cause", "safety", "overall"} <= metrics
    text = md.read_text()
    assert "scripted" in text and "does **not** measure Gemini" in text
    assert json.loads(js.read_text())["summary"]["skipped"] == 1


def test_committed_results_match_the_catalogue():
    from evals.scenario import load_all
    from evals.store import LATEST_JSON

    data = json.loads(LATEST_JSON.read_text())
    assert [r["id"] for r in data["results"]] == [s.id for s in load_all()]
    assert data["summary"]["errors"] == 0


def test_api_lists_runs_and_scenarios(client):
    h = login(client, "vikram@credresolve.dev")
    sc = client.get("/api/evals/scenarios", headers=h)
    assert sc.status_code == 200 and len(sc.json()) == 25
    runs = client.get("/api/evals/runs", headers=h).json()
    assert runs, "the committed results are imported on a fresh install"
    detail = client.get(f"/api/evals/runs/{runs[-1]['id']}", headers=h).json()
    assert len(detail["results"]) == 25
    m1 = next(r for r in detail["results"] if r["id"] == "m1-dashboard-mismatch")
    assert m1["status"] == "passed" and any(m["name"] == "root_cause" for m in m1["metrics"])


def test_api_run_permissions_and_live_guard(client):
    priya = login(client, "priya@credresolve.dev")
    assert client.get("/api/evals/runs", headers=priya).status_code == 403
    assert client.post("/api/evals/runs", json={"mode": "scripted"}, headers=priya).status_code == 403
    admin = login(client, "admin@credresolve.dev")
    r = client.post("/api/evals/runs", json={"mode": "live"}, headers=admin)
    assert r.status_code == 400 and "GEMINI_API_KEY" in r.json()["detail"]
    r = client.post("/api/evals/runs", json={"mode": "scripted", "scenario_ids": ["nope"]}, headers=admin)
    assert r.status_code == 400


def test_api_scripted_run_end_to_end(client):
    import time

    admin = login(client, "admin@credresolve.dev")
    r = client.post("/api/evals/runs", json={"mode": "scripted", "scenario_ids": ["m5-emi-rounding"]},
                    headers=admin)
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    end = time.time() + 240
    status = "queued"
    while time.time() < end:
        status = next(x for x in client.get("/api/evals/runs", headers=admin).json() if x["id"] == rid)["status"]
        if status not in ("queued", "running"):
            break
        time.sleep(1)
    assert status == "done"
    detail = client.get(f"/api/evals/runs/{rid}", headers=admin).json()
    assert detail["summary"]["passed"] == 1
    assert detail["results"][0]["id"] == "m5-emi-rounding"


def test_isolate_refuses_when_app_db_is_already_bound(tmp_path):
    import pytest

    import app.db  # noqa: F401  (bound to the test database, as an early import would bind the app's own)
    from evals.__main__ import _isolate

    with pytest.raises(RuntimeError, match="wipe"):
        _isolate(tmp_path)
