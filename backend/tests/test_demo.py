"""Demo mode: one-click scenario starts, scripted replays in the background, per-thread routers."""
import threading
import time

from .conftest import login


def _wait_idle(sid: str, timeout: float = 60) -> None:
    from app.api import demo

    end = time.time() + timeout
    while time.time() < end:
        if sid not in demo._busy:
            return
        time.sleep(0.1)
    raise AssertionError(f"demo {sid} still running")


def test_lists_five_scenarios(client):
    h = login(client, "vikram@credresolve.dev")
    r = client.get("/api/demo/scenarios", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert [s["number"] for s in body["scenarios"]] == [1, 2, 3, 4, 5]
    assert body["live_available"] is False  # fake provider in tests
    assert body["scenarios"][0]["requester"]["name"] == "Priya Sharma"


def test_live_mode_needs_a_key(client):
    h = login(client, "vikram@credresolve.dev")
    r = client.post("/api/demo/scenarios/dashboard/start", json={"mode": "live"}, headers=h)
    assert r.status_code == 409


def test_unknown_scenario(client):
    h = login(client, "vikram@credresolve.dev")
    assert client.post("/api/demo/scenarios/nope/start", json={}, headers=h).status_code == 404


def test_replay_runs_in_background_and_is_followable(client, monkeypatch):
    from app.api import demo

    monkeypatch.setattr(demo, "REPLAY_PACE_S", 0)
    h = login(client, "meera@credresolve.dev")  # an approver, not the scenario's requester
    r = client.post("/api/demo/scenarios/calling_hours/start", json={"mode": "replay"}, headers=h)
    assert r.status_code == 200, r.text
    cid = r.json()["case_id"]
    _wait_idle("calling_hours")

    case = client.get(f"/api/cases/{cid}", headers=h)
    assert case.status_code == 200  # the starter was added as an observer
    assert case.json()["type"] == "config"

    latest = {s["id"]: s["latest"] for s in client.get("/api/demo/scenarios", headers=h).json()["scenarios"]}
    assert latest["calling_hours"]["case_id"] == cid
    assert latest["calling_hours"]["mode"] == "replay"


def test_conflict_scenario_plays_once(client, monkeypatch):
    """Scenario 4 lives on the shared CR-1004 case, so a second start just opens it.

    The replay itself is stubbed here: other test modules play Scenario 4 on CR-1004.
    """
    from app.api import demo

    played = iter([False, True])
    monkeypatch.setattr(demo, "_conflict_played", lambda db, cid: next(played))
    monkeypatch.setattr(demo.replay, "play", lambda sid, cid, **kw: None)
    h = login(client, "ananya@credresolve.dev")
    first = client.post("/api/demo/scenarios/conflict/start", json={"mode": "replay"}, headers=h)
    assert first.status_code == 200, first.text
    assert first.json()["already_played"] is False
    _wait_idle("conflict")
    again = client.post("/api/demo/scenarios/conflict/start", json={"mode": "replay"}, headers=h)
    assert again.status_code == 200
    assert again.json()["already_played"] is True
    assert again.json()["case_id"] == first.json()["case_id"]


def test_use_router_is_per_thread():
    from app.llm.fake import FakeProvider
    from app.llm.router import LLMRouter, get_router, set_router, use_router

    set_router(LLMRouter(FakeProvider()))
    shared = get_router()
    mine = LLMRouter(FakeProvider())
    seen: list = []
    with use_router(mine):
        assert get_router() is mine
        t = threading.Thread(target=lambda: seen.append(get_router()))
        t.start()
        t.join()
    assert seen == [shared]
    assert get_router() is shared
    set_router(None)
