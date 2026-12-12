import os
import sys
from pathlib import Path

import pytest

# Isolated in-memory-ish DB and fake LLM for every test session.
TMP = Path(__file__).parent / ".tmp"
TMP.mkdir(exist_ok=True)
os.environ["DATABASE_URL"] = f"sqlite:///{(TMP / 'test.db').as_posix()}"
os.environ["LLM_PROVIDER"] = "fake"
os.environ["GITHUB_TOKEN"] = ""  # never let tests reach the real GitHub
os.environ["PATCHES_DIR"] = str(TMP / "patches")
os.environ["KNOWLEDGE_EMBEDDINGS"] = "false"
os.environ["FOLLOWUP_SCHEDULER"] = "false"
os.environ["GITHUB_WEBHOOK_SECRET"] = "test-webhook-secret"
os.environ["JWT_SECRET"] = "test-secret-that-is-at-least-32-bytes-long"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, engine  # noqa: E402


@pytest.fixture(scope="session")
def client():
    Base.metadata.drop_all(engine)
    from app.main import app

    with TestClient(app) as c:
        yield c


def login(client, email: str) -> dict:
    r = client.post("/api/auth/login", json={"email": email, "password": "demo1234"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}
