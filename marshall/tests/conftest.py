"""Marshall test fixtures.

Forces deterministic mode so tests never touch the LLM API or external
mock services, regardless of the developer's local .env.
"""

from __future__ import annotations

import os

os.environ["MARSHALL_LLM_ENABLED"] = "0"  # must be set before importing app
os.environ["SESSION_STORE"] = "memory"
# The service now defaults to AUTH_MODE=jwt. These channel tests exercise the
# demo identity path, so they opt in explicitly; auth tests override per test.
os.environ["AUTH_MODE"] = "demo"

import pytest
from fastapi.testclient import TestClient

from marshall.app.main import app
from marshall.app.sessions import chat_sessions
from marshall.app.voice_sessions import voice_sessions


@pytest.fixture(autouse=True)
def _clean_sessions():
    chat_sessions.clear()
    voice_sessions.clear()
    yield
    chat_sessions.clear()
    voice_sessions.clear()


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def session_id(client) -> str:
    resp = client.post("/api/chat/sessions", json={"customer_id": "cust_test_001"})
    assert resp.status_code == 200
    return resp.json()["session_id"]
