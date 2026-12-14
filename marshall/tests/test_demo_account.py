"""Demo sessions are linked to the mock account; others are not."""

from __future__ import annotations

from marshall.app import main
from taylor.core.state import AuthLevel


def test_verified_demo_session_gets_the_mock_account(monkeypatch):
    monkeypatch.setattr(main, "demo_mode", lambda: True)
    assert main.demo_account_id(AuthLevel.VERIFIED) == "ACC-001"
    assert main.demo_account_id(AuthLevel.ANONYMOUS) is None


def test_no_account_outside_demo_mode(monkeypatch):
    monkeypatch.setattr(main, "demo_mode", lambda: False)
    assert main.demo_account_id(AuthLevel.VERIFIED) is None
