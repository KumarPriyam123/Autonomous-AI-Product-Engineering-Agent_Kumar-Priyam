import time

from app.core import audit
from app.db import SessionLocal

from .conftest import login


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_login_rejects_bad_password(client):
    r = client.post("/api/auth/login", json={"email": "priya@credresolve.dev", "password": "nope"})
    assert r.status_code == 401


def test_demo_users_seeded_for_every_role(client):
    roles = {u["role"] for u in client.get("/api/auth/demo-users").json()}
    assert roles == {"requester", "pm", "engineer", "approver", "compliance", "admin"}


def test_case_lifecycle_and_rbac(client):
    priya = login(client, "priya@credresolve.dev")
    rahul = login(client, "rahul@credresolve.dev")
    vikram = login(client, "vikram@credresolve.dev")

    r = client.post("/api/cases", json={"message": "The collection dashboard is showing incorrect numbers."},
                    headers=priya)
    assert r.status_code == 201, r.text
    case = r.json()
    assert case["key"].startswith("CR-")

    # the background (placeholder) agent run posts a reply
    for _ in range(50):
        msgs = client.get(f"/api/cases/{case['id']}", headers=priya).json()["messages"]
        if any(m["author_type"] == "agent" for m in msgs):
            break
        time.sleep(0.05)
    assert any(m["author_type"] == "agent" for m in msgs)

    # another requester cannot see Priya's case; an engineer can
    assert client.get(f"/api/cases/{case['id']}", headers=rahul).status_code == 403
    assert client.get(f"/api/cases/{case['id']}", headers=vikram).status_code == 200

    # requesters cannot manage faults
    assert client.get("/api/faults", headers=priya).status_code == 403


def test_audit_chain_detects_tampering(client):
    admin = login(client, "admin@credresolve.dev")
    assert client.get("/api/audit/verify", headers=admin).json()["ok"] is True
    db = SessionLocal()
    try:
        from app.models import AuditLog

        row = db.query(AuditLog).order_by(AuditLog.id).first()
        row.action = "tampered"
        db.commit()
        assert audit.verify_chain(db)["ok"] is False
        row.action = "system.seed"
        db.commit()
        assert audit.verify_chain(db)["ok"] is True
    finally:
        db.close()
