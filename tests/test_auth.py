"""Registration, login, logout, sessions, CSRF, lockout, password changes."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update

from app.db import session_scope
from app.models import AuditEvent, User, UserSession
from tests.conftest import PASSWORD, login, make_user, new_client

REG = {"full_name": "Grace Hopper", "email": "Grace@Example.com", "password": PASSWORD, "confirm_password": PASSWORD}


def test_register_creates_normal_user_with_argon2_and_session():
    c = new_client()
    r = c.post("/api/auth/register", json=REG)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["user"]["role"] == "user" and body["user"]["email"] == "grace@example.com"
    assert body["verification_email_sent"] is False  # no SMTP configured → nothing pretends to be sent
    assert body["api_key"] == {"mode": "personal", "configured": False, "status": None, "hint": None, "last_validated_at": None}
    cookie = r.headers["set-cookie"].lower()
    assert "chef_session=" in cookie and "httponly" in cookie and "samesite=lax" in cookie
    assert "csrf" not in cookie  # the CSRF token is only in the JSON body, never a cookie
    with session_scope() as db:
        user = db.scalar(select(User))
        assert user.password_hash.startswith("$argon2id$") and PASSWORD not in user.password_hash
        token_hash = db.scalar(select(UserSession.token_hash))
        assert len(token_hash) == 64 and token_hash not in r.headers["set-cookie"]  # only a digest is stored
    assert c.get("/api/auth/me").json()["user"]["full_name"] == "Grace Hopper"


def test_register_rejects_role_escalation_and_bad_input():
    c = new_client()
    r = c.post("/api/auth/register", json={**REG, "role": "admin"})
    assert r.status_code == 201 and r.json()["user"]["role"] == "user"  # extra field ignored

    assert new_client().post("/api/auth/register", json={**REG, "email": "GRACE@example.com"}).json()["error"]["code"] == "email_taken"
    assert new_client().post("/api/auth/register", json={**REG, "email": "x@y.com", "confirm_password": "Different-Pass-99"}).status_code == 400
    r = new_client().post("/api/auth/register", json={**REG, "email": "a@b.com", "password": "password123", "confirm_password": "password123"})
    assert r.json()["error"]["code"] == "weak_password"
    r = new_client().post("/api/auth/register", json={**REG, "email": "not-an-email"})
    assert r.status_code == 422 and PASSWORD not in r.text  # input never echoed
    r = new_client().post("/api/auth/register", json={**REG, "email": "z@b.com", "full_name": "<script>"})
    assert r.status_code == 422


def test_login_logout_and_invalid_credentials():
    make_user("ann@example.com")
    c = new_client()
    bad = c.post("/api/auth/login", json={"email": "ann@example.com", "password": "Wrong-Password-1"})
    missing = c.post("/api/auth/login", json={"email": "nobody@example.com", "password": "Wrong-Password-1"})
    # Same response for unknown email and wrong password (no account enumeration).
    assert bad.status_code == missing.status_code == 401 and bad.json() == missing.json()

    c = login("ANN@example.com")
    assert c.get("/api/auth/me").status_code == 200
    assert c.post("/api/auth/logout").status_code == 200
    assert c.get("/api/auth/me").status_code == 401
    with session_scope() as db:
        assert db.scalar(select(UserSession.revoked_at)) is not None
        types = set(db.scalars(select(AuditEvent.event_type)))
        assert {"auth.login_failed", "auth.login", "auth.logout"} <= types


def test_csrf_and_origin_required_for_state_changes():
    make_user("ann@example.com")
    c = login("ann@example.com")
    token = c.headers.pop("X-CSRF-Token")
    r = c.post("/api/auth/logout")
    assert r.status_code == 403 and r.json()["error"]["code"] == "csrf_failed"
    r = c.post("/api/auth/logout", headers={"X-CSRF-Token": "forged"})
    assert r.status_code == 403
    r = c.post("/api/auth/logout", headers={"X-CSRF-Token": token, "Origin": "https://evil.example"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden_origin"
    r = new_client().post("/api/auth/login", json={"email": "ann@example.com", "password": PASSWORD},
                          headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    assert c.post("/api/auth/logout", headers={"X-CSRF-Token": token}).status_code == 200


def test_session_expiration_idle_and_absolute():
    make_user("ann@example.com")
    c = login("ann@example.com")
    with session_scope() as db:
        db.execute(update(UserSession).values(last_seen_at=datetime.now(timezone.utc) - timedelta(days=2)))
    assert c.get("/api/auth/me").status_code == 401  # idle timeout (default 24h)

    c = login("ann@example.com")
    with session_scope() as db:
        db.execute(update(UserSession).where(UserSession.revoked_at.is_(None))
                   .values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
    assert c.get("/api/auth/me").status_code == 401  # absolute expiry


def test_brute_force_lockout_and_rate_limit():
    make_user("ann@example.com")
    c = new_client()
    for _ in range(5):
        assert c.post("/api/auth/login", json={"email": "ann@example.com", "password": "Wrong-Password-1"}).status_code == 401
    r = c.post("/api/auth/login", json={"email": "ann@example.com", "password": PASSWORD})
    assert r.status_code == 423 and r.json()["error"]["code"] == "account_locked"  # correct password still refused
    # Per-IP limiter: 10 attempts per 5 minutes.
    codes = [c.post("/api/auth/login", json={"email": f"x{i}@example.com", "password": "Wrong-Password-1"}).status_code
             for i in range(6)]
    assert codes[-1] == 429


def test_disabled_account_cannot_sign_in_or_use_existing_session():
    uid = make_user("ann@example.com")
    c = login("ann@example.com")
    with session_scope() as db:
        db.get(User, uid).is_active = False
    assert c.get("/api/auth/me").status_code == 401
    r = new_client().post("/api/auth/login", json={"email": "ann@example.com", "password": PASSWORD})
    assert r.status_code == 403 and r.json()["error"]["code"] == "account_disabled"


def test_password_change_revokes_other_sessions():
    make_user("ann@example.com")
    first, second = login("ann@example.com"), login("ann@example.com")
    new = "Another-Strong-Pass-7"
    r = second.post("/api/account/password", json={"current_password": "Wrong-Password-1", "new_password": new, "confirm_password": new})
    assert r.status_code == 401
    r = second.post("/api/account/password", json={"current_password": PASSWORD, "new_password": new, "confirm_password": new})
    assert r.status_code == 200
    assert first.get("/api/auth/me").status_code == 401  # other session signed out
    assert second.get("/api/auth/me").status_code == 200
    login("ann@example.com", new)


def test_initial_admin_must_change_password_before_using_product():
    make_user("root@example.com", role="admin", must_change_password=True)
    c = login("root@example.com")
    assert c.get("/api/auth/me").json()["user"]["must_change_password"] is True
    assert c.get("/api/projects").json()["error"]["code"] == "password_change_required"
    assert c.get("/api/admin/overview").status_code == 403
    new = "Fresh-Admin-Pass-2026"
    assert c.post("/api/account/password", json={"current_password": PASSWORD, "new_password": new, "confirm_password": new}).status_code == 200
    assert c.get("/api/admin/overview").status_code == 200


def test_registration_can_be_closed_by_admin(admin_client):
    assert admin_client.patch("/api/admin/settings", json={"registration_open": False}).json()["registration_open"] is False
    r = new_client().post("/api/auth/register", json=REG)
    assert r.status_code == 403 and r.json()["error"]["code"] == "registration_closed"


def test_admin_cli_never_overwrites_and_never_prints_password(monkeypatch, capsys):
    import chef_admin

    monkeypatch.setenv("ADMIN_EMAIL", "Boss@Example.com")
    monkeypatch.setenv("ADMIN_INITIAL_PASSWORD", "Initial-Admin-Pass-1")
    assert chef_admin.main(["create-admin"]) == 0
    out = capsys.readouterr().out
    assert "Initial-Admin-Pass-1" not in out and "boss@example.com" in out
    with session_scope() as db:
        admin = db.scalar(select(User))
        assert admin.role == "admin" and admin.must_change_password and admin.email == "boss@example.com"
        original_hash = admin.password_hash

    monkeypatch.setenv("ADMIN_INITIAL_PASSWORD", "Different-Admin-Pass-2")
    assert chef_admin.main(["create-admin"]) == 0
    assert "already exists" in capsys.readouterr().out
    with session_scope() as db:
        assert db.scalar(select(User.password_hash)) == original_hash  # unchanged

    monkeypatch.setenv("ADMIN_EMAIL", "weak@example.com")
    monkeypatch.setenv("ADMIN_INITIAL_PASSWORD", "short")
    assert chef_admin.main(["create-admin"]) == 2


def test_first_registered_user_is_not_admin():
    r = new_client().post("/api/auth/register", json=REG)
    assert r.json()["user"]["role"] == "user"


def test_admin_cli_reset_password(monkeypatch, capsys):
    import chef_admin

    make_user("ann@example.com", role="admin")
    old = login("ann@example.com")
    with session_scope() as db:
        db.execute(update(User).values(failed_login_count=3, locked_until=datetime.now(timezone.utc) + timedelta(minutes=10)))

    monkeypatch.setenv("CHEF_RESET_PASSWORD", "weak")
    assert chef_admin.main(["reset-password", "--email", "ann@example.com"]) == 2
    monkeypatch.setenv("CHEF_RESET_PASSWORD", "Recovered-Admin-Pass-5")
    assert chef_admin.main(["reset-password", "--email", "nobody@example.com"]) == 1
    assert chef_admin.main(["reset-password", "--email", "ANN@example.com"]) == 0
    assert "Recovered-Admin-Pass-5" not in capsys.readouterr().out

    assert old.get("/api/auth/me").status_code == 401  # existing sessions revoked
    c = login("ann@example.com", "Recovered-Admin-Pass-5")  # lockout cleared, new password works
    assert c.get("/api/auth/me").json()["user"]["must_change_password"] is False
    with session_scope() as db:
        assert db.scalar(select(AuditEvent).where(AuditEvent.event_type == "auth.password_reset")) is not None

    assert chef_admin.main(["reset-password", "--email", "ann@example.com", "--require-change"]) == 0
    assert login("ann@example.com", "Recovered-Admin-Pass-5").get("/api/auth/me").json()["user"]["must_change_password"] is True


def test_password_may_contain_name_and_email():
    pw = "Yashmalik-Dummy-42"
    r = new_client().post("/api/auth/register", json={"full_name": "Yash Dummy", "email": "yashmalik@example.com",
                                                      "password": pw, "confirm_password": pw})
    assert r.status_code == 201, r.text


def test_password_minimum_length_is_eight():
    from app.security import password_problems

    assert password_problems("Ab3$efgh") == []                     # 8 characters, mixed → accepted
    assert "Use at least 8 characters." in password_problems("Ab3$efg")  # 7 → rejected
    pw = "Gr8-Pass"
    r = new_client().post("/api/auth/register", json={"full_name": "Eight Chars", "email": "eight@example.com",
                                                      "password": pw, "confirm_password": pw})
    assert r.status_code == 201, r.text
