"""Tests for registration, authentication, password policy, recovery, and RBAC."""

from __future__ import annotations

from datetime import timedelta

from app.extensions import db
from app.models.user import User
from app.utils.constants import ACCOUNT_DEACTIVATED, ACCOUNT_SUSPENDED, ROLE_DONOR, ROLE_REQUESTER
from app.utils.security import generate_secure_token, hash_token, utc_now
from tests.conftest import get_csrf_token, login_as, logout, make_admin, make_donor, make_user


def test_donor_registration_and_hashing(client, app):
    token = get_csrf_token(client, "/auth/register/donor")
    resp = client.post(
        "/auth/register/donor",
        data={
            "csrf_token": token,
            "full_name": "Sara Khan",
            "email": "Sara.Khan@example.com",
            "phone": "+92 300 5551234",
            "blood_group": "A+",
            "province": "Punjab",
            "city": "Lahore",
            "general_area": "Model Town",
            "availability_status": "available",
            "contact_sharing_consent": "y",
            "password": "SafePassword!9",
            "confirm_password": "SafePassword!9",
            "accept_terms": "y",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert "/donor/dashboard" in resp.headers["Location"]

    with app.app_context():
        user = User.query.filter_by(email="sara.khan@example.com").first()
        assert user is not None
        assert user.role == ROLE_DONOR
        assert user.password_hash != "SafePassword!9"
        assert user.check_password("SafePassword!9")
        assert user.donor_profile.blood_group == "A+"
        assert user.donor_profile.city == "Lahore"


def test_requester_registration_and_duplicate_prevention(client, app):
    token = get_csrf_token(client, "/auth/register/requester")
    payload = {
        "csrf_token": token,
        "full_name": "Imran Ali",
        "email": "imran@example.com",
        "phone": "03001234567",
        "password": "SafePassword!9",
        "confirm_password": "SafePassword!9",
        "accept_terms": "y",
    }
    first = client.post("/auth/register/requester", data=payload, follow_redirects=False)
    assert first.status_code == 302
    assert "/requester/dashboard" in first.headers["Location"]
    logout(client)

    token2 = get_csrf_token(client, "/auth/register/requester")
    payload["csrf_token"] = token2
    dup = client.post("/auth/register/requester", data=payload)
    assert dup.status_code == 400
    assert "already exists" in dup.get_data(as_text=True)


def test_invalid_registration_weak_password_and_bad_phone(client):
    token = get_csrf_token(client, "/auth/register/requester")
    resp = client.post(
        "/auth/register/requester",
        data={
            "csrf_token": token,
            "full_name": "Bad Input",
            "email": "bad@example.com",
            "phone": "123",
            "password": "weak",
            "confirm_password": "weak",
            "accept_terms": "y",
        },
    )
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "valid phone number" in html.lower()
    assert "at least 8 characters" in html.lower()


def test_login_logout_and_role_redirection(client, app):
    with app.app_context():
        make_donor(email="d1@example.com")
        make_user(email="r1@example.com", role=ROLE_REQUESTER)
        make_admin(email="a1@example.com")

    resp = login_as(client, "d1@example.com")
    assert resp.status_code == 302
    assert "/donor/dashboard" in resp.headers["Location"]
    logout(client)

    resp = login_as(client, "r1@example.com")
    assert resp.status_code == 302
    assert "/requester/dashboard" in resp.headers["Location"]
    logout(client)

    resp = login_as(client, "a1@example.com", password="AdminP@ss1")
    assert resp.status_code == 302
    assert "/admin/dashboard" in resp.headers["Location"]


def test_login_rate_limiting_and_suspended_account(client, app):
    with app.app_context():
        make_user(email="susp@example.com", status=ACCOUNT_SUSPENDED)
        make_user(email="deact@example.com", status=ACCOUNT_DEACTIVATED)

    assert login_as(client, "susp@example.com").status_code == 403
    assert login_as(client, "deact@example.com").status_code == 403

    # Trigger rate limit (TestingConfig max = 5)
    for _ in range(5):
        r = login_as(client, "nobody@example.com", password="WrongPassword!1")
        assert r.status_code == 401
    blocked = login_as(client, "nobody@example.com", password="WrongPassword!1")
    assert blocked.status_code == 429


def test_rbac_blocks_cross_role_access(client, app):
    with app.app_context():
        make_donor(email="donor_rbac@example.com")
        make_user(email="req_rbac@example.com", role=ROLE_REQUESTER)

    login_as(client, "donor_rbac@example.com")
    assert client.get("/admin/dashboard").status_code == 403
    assert client.get("/requester/dashboard").status_code == 403
    logout(client)

    login_as(client, "req_rbac@example.com")
    assert client.get("/admin/dashboard").status_code == 403
    assert client.get("/donor/dashboard").status_code == 403
    assert client.get("/donor/profile/edit").status_code == 403


def test_safe_redirect_prevents_open_redirect(client, app):
    with app.app_context():
        make_donor(email="safe@example.com")
    token = get_csrf_token(client, "/auth/login")
    resp = client.post(
        "/auth/login?next=https://evil.example/phish",
        data={"csrf_token": token, "email": "safe@example.com", "password": "StrongP@ss1"},
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert "evil.example" not in resp.headers["Location"]
    assert "/donor/dashboard" in resp.headers["Location"]


def test_admin_assisted_recovery_and_change_password(client, app):
    with app.app_context():
        user = make_donor(email="recover@example.com")[0]
        raw = generate_secure_token()
        user.recovery_token_hash = hash_token(raw)
        user.recovery_token_expires_at = utc_now() + timedelta(hours=2)
        db.session.commit()

    # Submit recovery request page works without claiming email was sent
    rec_token = get_csrf_token(client, "/auth/account-recovery")
    rec_resp = client.post(
        "/auth/account-recovery",
        data={"csrf_token": rec_token, "email": "recover@example.com", "note": "Need help"},
    )
    assert rec_resp.status_code == 200
    assert "no automated email was sent" in rec_resp.get_data(as_text=True).lower()

    # Consume recovery link
    rst_token = get_csrf_token(client, f"/auth/reset-password/{raw}")
    rst_resp = client.post(
        f"/auth/reset-password/{raw}",
        data={
            "csrf_token": rst_token,
            "password": "NewStrongPassword!2",
            "confirm_password": "NewStrongPassword!2",
        },
        follow_redirects=False,
    )
    assert rst_resp.status_code == 302

    # Sign in with new password and test change-password
    assert login_as(client, "recover@example.com", password="NewStrongPassword!2").status_code == 302
    ch_token = get_csrf_token(client, "/auth/change-password")
    ch_resp = client.post(
        "/auth/change-password",
        data={
            "csrf_token": ch_token,
            "current_password": "NewStrongPassword!2",
            "new_password": "FinalPassword!3",
            "confirm_password": "FinalPassword!3",
        },
        follow_redirects=False,
    )
    assert ch_resp.status_code == 302
    logout(client)
    assert login_as(client, "recover@example.com", password="FinalPassword!3").status_code == 302
