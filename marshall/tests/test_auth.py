from __future__ import annotations

from marshall.app.auth import decode_token, issue_token


def test_jwt_round_trip_and_claims(monkeypatch):
    monkeypatch.setenv("JWT_ISSUER", "test-issuer")
    token = issue_token(
        customer_id="cust-1",
        tenant_id="tenant-a",
        auth_level="verified",
        secret=b"test-secret",
        now=1_000,
    )

    identity = decode_token(token, secret=b"test-secret", now=1_001)

    assert identity.customer_id == "cust-1"
    assert identity.tenant_id == "tenant-a"
    assert identity.auth_level == "verified"


def test_expired_and_tampered_tokens_are_rejected(monkeypatch):
    monkeypatch.setenv("JWT_ISSUER", "test-issuer")
    token = issue_token(
        customer_id="cust-1",
        secret=b"test-secret",
        ttl_seconds=10,
        now=1_000,
    )

    try:
        decode_token(token, secret=b"test-secret", now=1_010)
    except ValueError as exc:
        assert str(exc) == "expired token"
    else:
        raise AssertionError("expired token was accepted")

    header, payload, signature = token.split(".")
    replacement = "a" if signature[-1] != "a" else "b"
    tampered = f"{header}.{payload}.{signature[:-1]}{replacement}"
    try:
        decode_token(tampered, secret=b"test-secret", now=1_001)
    except ValueError as exc:
        assert str(exc) == "invalid token signature"
    else:
        raise AssertionError("tampered token was accepted")


def test_jwt_mode_requires_bearer_token(client, monkeypatch):
    monkeypatch.setenv("AUTH_MODE", "jwt")
    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret")

    response = client.post("/api/chat/sessions", json={})

    assert response.status_code == 401
    assert response.json()["detail"] == "Bearer token required"


def test_jwt_mode_enforces_tenant_and_customer_isolation(client, monkeypatch):
    monkeypatch.setenv("AUTH_MODE", "jwt")
    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret")
    owner_token = issue_token(
        customer_id="cust-owner",
        tenant_id="tenant-a",
        secret=b"test-secret",
    )
    other_token = issue_token(
        customer_id="cust-other",
        tenant_id="tenant-a",
        secret=b"test-secret",
    )

    response = client.post(
        "/api/chat/sessions",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={},
    )
    session_id = response.json()["session_id"]

    response = client.post(
        f"/api/chat/sessions/{session_id}/messages",
        headers={"Authorization": f"Bearer {other_token}"},
        json={"message": "hello"},
    )

    assert response.status_code == 404


def test_demo_token_endpoint_is_local_only(client, monkeypatch):
    monkeypatch.setenv("AUTH_MODE", "demo")
    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret")

    response = client.post(
        "/api/auth/demo-token",
        json={"customer_id": "cust-demo", "tenant_id": "tenant-demo"},
    )

    assert response.status_code == 200
    assert response.json()["token_type"] == "bearer"
    assert decode_token(response.json()["access_token"], secret=b"test-secret").customer_id == "cust-demo"


def test_demo_token_endpoint_disabled_in_jwt_mode(client, monkeypatch):
    monkeypatch.setenv("AUTH_MODE", "jwt")

    response = client.post("/api/auth/demo-token", json={})

    assert response.status_code == 404


# ── Fail-closed configuration ────────────────────────────────────────────────

import pytest  # noqa: E402

from marshall.app.auth import AuthConfigError, auth_mode, validate_auth_config  # noqa: E402


def test_unset_auth_mode_defaults_to_jwt_and_requires_token(client, monkeypatch):
    monkeypatch.delenv("AUTH_MODE", raising=False)
    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret")

    assert auth_mode() == "jwt"
    response = client.post("/api/chat/sessions", json={"auth_level": "verified"})
    assert response.status_code == 401


def test_unset_auth_mode_ignores_client_claimed_identity(client, monkeypatch):
    """A client must not be able to pick customer_id / step_up without a token."""
    monkeypatch.delenv("AUTH_MODE", raising=False)
    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret")

    response = client.post(
        "/api/voice/sessions",
        json={"customer_id": "someone-else", "auth_level": "step_up"},
    )
    assert response.status_code == 401


def test_demo_token_endpoint_and_widget_disabled_by_default(client, monkeypatch):
    monkeypatch.delenv("AUTH_MODE", raising=False)
    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret")

    assert client.post("/api/auth/demo-token", json={}).status_code == 404
    assert client.get("/chat").status_code == 404


@pytest.mark.parametrize("bad", ["production", "none", "off", "true", ""])
def test_unknown_auth_mode_fails_closed_not_open(client, monkeypatch, bad):
    monkeypatch.setenv("AUTH_MODE", bad)
    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret")

    with pytest.raises(AuthConfigError):
        auth_mode()
    response = client.post("/api/chat/sessions", json={})
    assert response.status_code == 500
    assert response.json()["detail"] == "server auth misconfigured"


def test_auth_mode_is_case_and_whitespace_insensitive(monkeypatch):
    monkeypatch.setenv("AUTH_MODE", " JWT ")
    assert auth_mode() == "jwt"


@pytest.mark.parametrize("secret", ["", "dev-secret-change-in-production", "CHANGEME"])
def test_startup_refuses_missing_or_placeholder_secret_in_jwt_mode(monkeypatch, secret):
    monkeypatch.setenv("AUTH_MODE", "jwt")
    monkeypatch.setenv("JWT_SECRET_KEY", secret)
    with pytest.raises(AuthConfigError):
        validate_auth_config()


def test_startup_accepts_real_secret_and_explicit_demo(monkeypatch):
    monkeypatch.setenv("AUTH_MODE", "jwt")
    monkeypatch.setenv("JWT_SECRET_KEY", "a-real-secret-value")
    assert validate_auth_config() == "jwt"

    monkeypatch.setenv("AUTH_MODE", "demo")
    monkeypatch.setenv("JWT_SECRET_KEY", "dev-secret-change-in-production")
    assert validate_auth_config() == "demo"


def test_placeholder_secret_cannot_verify_tokens_in_jwt_mode(monkeypatch):
    monkeypatch.setenv("AUTH_MODE", "jwt")
    monkeypatch.setenv("JWT_SECRET_KEY", "dev-secret-change-in-production")
    with pytest.raises(AuthConfigError):
        issue_token(customer_id="cust-1")
