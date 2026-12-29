"""Shared Pytest fixtures and helpers for LifeLink tests."""

from __future__ import annotations

import re
from datetime import date, timedelta

import pytest

from app import create_app
from app.extensions import db as _db
from app.models.blood_request import BloodRequest
from app.models.donor import DonorProfile
from app.models.user import User
from app.services.request_service import calculate_expires_at, generate_reference_code
from app.utils.constants import (
    ACCOUNT_ACTIVE,
    AVAILABILITY_AVAILABLE,
    REQUEST_PENDING,
    ROLE_ADMIN,
    ROLE_DONOR,
    ROLE_REQUESTER,
    URGENCY_NORMAL,
    VISIBILITY_PUBLIC,
)
from app.utils.security import utc_now

CSRF_RE = re.compile(r'name="csrf_token"[^>]*value="([^"]+)"')
CSRF_META_RE = re.compile(r'name="csrf-token"[^>]*content="([^"]+)"')


@pytest.fixture()
def app():
    application = create_app("testing")
    with application.app_context():
        _db.create_all()
        yield application
        _db.session.remove()
        _db.drop_all()
        _db.engine.dispose()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def db_session(app):
    return _db.session


def get_csrf_token(client, url: str = "/auth/login") -> str:
    """Extract a valid CSRF token from a GET response."""
    resp = client.get(url)
    html = resp.get_data(as_text=True)
    match = CSRF_RE.search(html) or CSRF_META_RE.search(html)
    assert match, f"No CSRF token found on {url}"
    return match.group(1)


def login_as(client, email: str, password: str = "StrongP@ss1"):
    token = get_csrf_token(client, "/auth/login")
    return client.post(
        "/auth/login",
        data={"csrf_token": token, "email": email, "password": password},
        follow_redirects=False,
    )


def logout(client):
    token = get_csrf_token(client, "/")
    return client.post("/auth/logout", data={"csrf_token": token}, follow_redirects=False)


def make_user(
    *,
    email: str,
    full_name: str = "Test User",
    phone: str = "+923001234567",
    password: str = "StrongP@ss1",
    role: str = ROLE_REQUESTER,
    status: str = ACCOUNT_ACTIVE,
) -> User:
    user = User(
        full_name=full_name,
        email=email.lower(),
        phone=phone,
        role=role,
        account_status=status,
        terms_accepted_at=utc_now(),
    )
    user.set_password(password)
    _db.session.add(user)
    _db.session.commit()
    return user


def make_donor(
    *,
    email: str = "donor@example.com",
    full_name: str = "Ayesha Donor",
    phone: str = "+923009876543",
    password: str = "StrongP@ss1",
    blood_group: str = "O+",
    province: str = "Khyber Pakhtunkhwa",
    city: str = "Peshawar",
    availability: str = AVAILABILITY_AVAILABLE,
    visibility: str = VISIBILITY_PUBLIC,
    contact_consent: bool = True,
    show_donation_count: bool = True,
    status: str = ACCOUNT_ACTIVE,
) -> tuple[User, DonorProfile]:
    user = make_user(
        email=email,
        full_name=full_name,
        phone=phone,
        password=password,
        role=ROLE_DONOR,
        status=status,
    )
    profile = DonorProfile(
        user_id=user.id,
        blood_group=blood_group,
        province=province,
        city=city,
        general_area="University Town",
        availability_status=availability,
        availability_updated_at=utc_now(),
        contact_sharing_consent=contact_consent,
        profile_visibility=visibility,
        show_donation_count=show_donation_count,
    )
    _db.session.add(profile)
    _db.session.commit()
    return user, profile


def make_admin(email: str = "admin@example.com", password: str = "AdminP@ss1") -> User:
    return make_user(email=email, full_name="Site Admin", role=ROLE_ADMIN, password=password)


def make_request(
    requester: User,
    *,
    blood_group: str = "O+",
    province: str = "Khyber Pakhtunkhwa",
    city: str = "Peshawar",
    hospital_name: str = "Lady Reading Hospital",
    urgency: str = URGENCY_NORMAL,
    required_date: date | None = None,
    status: str = REQUEST_PENDING,
    is_public: bool = True,
    patient_reference: str = "Patient A.K.",
    expires_at=None,
) -> BloodRequest:
    rdate = required_date or (date.today() + timedelta(days=2))
    req = BloodRequest(
        reference_code=generate_reference_code(),
        requester_id=requester.id,
        patient_reference=patient_reference,
        blood_group=blood_group,
        units_required=2,
        hospital_name=hospital_name,
        province=province,
        city=city,
        urgency_level=urgency,
        required_date=rdate,
        is_public=is_public,
        status=status,
        expires_at=expires_at or calculate_expires_at(rdate, urgency),
    )
    _db.session.add(req)
    _db.session.commit()
    return req
