"""Tests for donor profile management, availability, privacy, and search filtering."""

from __future__ import annotations

from datetime import timedelta

from app.extensions import db
from app.models.donor import DonorProfile
from app.services.donor_service import expire_stale_availabilities
from app.utils.constants import (
    ACCOUNT_SUSPENDED,
    AVAILABILITY_AVAILABLE,
    AVAILABILITY_UNAVAILABLE,
    VISIBILITY_HIDDEN,
    VISIBILITY_REGISTERED,
)
from app.utils.security import utc_now
from tests.conftest import get_csrf_token, login_as, logout, make_donor, make_user


def test_donor_profile_edit_and_availability_persists(client, app):
    with app.app_context():
        _, profile = make_donor(email="edit@example.com", city="Peshawar", blood_group="O+")
        profile_id = profile.id

    login_as(client, "edit@example.com")
    token = get_csrf_token(client, "/donor/profile/edit")
    resp = client.post(
        "/donor/profile/edit",
        data={
            "csrf_token": token,
            "full_name": "Updated Donor",
            "phone": "+923001112233",
            "blood_group": "B-",
            "province": "Khyber Pakhtunkhwa",
            "city": "Swat",
            "general_area": "Mingora",
            "availability_status": AVAILABILITY_AVAILABLE,
            "bio": "Happy to volunteer when available.",
            "profile_visibility": "public",
            "contact_sharing_consent": "y",
            "show_donation_count": "y",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert "Updated Donor" in resp.get_data(as_text=True)

    # Toggle availability via AJAX
    ajax_resp = client.post(
        "/donor/availability",
        data={"csrf_token": get_csrf_token(client, "/donor/dashboard"), "status": "unavailable"},
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert ajax_resp.status_code == 200
    assert ajax_resp.get_json()["status"] == "unavailable"

    logout(client)
    login_as(client, "edit@example.com")
    with app.app_context():
        refreshed = db.session.get(DonorProfile, profile_id)
        assert refreshed.city == "Swat"
        assert refreshed.blood_group == "B-"
        assert refreshed.availability_status == AVAILABILITY_UNAVAILABLE


def test_search_filters_privacy_and_visibility(client, app):
    with app.app_context():
        make_donor(
            email="pub1@example.com",
            full_name="Public Peshawar",
            phone="+923110000001",
            blood_group="O-",
            province="Khyber Pakhtunkhwa",
            city="Peshawar",
            availability=AVAILABILITY_AVAILABLE,
        )
        make_donor(
            email="pub2@example.com",
            full_name="Lahore Unavailable",
            phone="+923110000002",
            blood_group="A+",
            province="Punjab",
            city="Lahore",
            availability=AVAILABILITY_UNAVAILABLE,
        )
        make_donor(
            email="regonly@example.com",
            full_name="Registered Only Donor",
            blood_group="O-",
            province="Khyber Pakhtunkhwa",
            city="Peshawar",
            visibility=VISIBILITY_REGISTERED,
        )
        make_donor(
            email="hid@example.com",
            full_name="Hidden Donor",
            blood_group="O-",
            province="Khyber Pakhtunkhwa",
            city="Peshawar",
            visibility=VISIBILITY_HIDDEN,
        )
        make_donor(
            email="susp_d@example.com",
            full_name="Suspended Donor",
            blood_group="O-",
            province="Khyber Pakhtunkhwa",
            city="Peshawar",
            status=ACCOUNT_SUSPENDED,
        )
        make_user(email="viewer@example.com")

    # Guest sees ONLY public active donors; never private phone/email
    res = client.get("/donors?blood_group=O-&province=Khyber+Pakhtunkhwa&city=Peshawar&availability=available")
    html = res.get_data(as_text=True)
    assert res.status_code == 200
    assert "Public Peshawar" in html
    assert "Registered Only Donor" not in html
    assert "Hidden Donor" not in html
    assert "Suspended Donor" not in html
    assert "+923110000001" not in html
    assert "pub1@example.com" not in html

    # Authenticated user sees registered_only donor, still not hidden/suspended
    login_as(client, "viewer@example.com")
    res_auth = client.get("/donors?blood_group=O-&city=Peshawar")
    auth_html = res_auth.get_data(as_text=True)
    assert "Public Peshawar" in auth_html
    assert "Registered Only Donor" in auth_html
    assert "Hidden Donor" not in auth_html
    assert "Suspended Donor" not in auth_html

    # Empty search state
    empty = client.get("/donors?blood_group=AB-&city=NowhereCity")
    assert empty.status_code == 200
    assert "No Matching Donors Found" in empty.get_data(as_text=True)


def test_search_pagination_and_city_api(client, app):
    with app.app_context():
        for i in range(14):
            make_donor(
                email=f"page{i}@example.com",
                full_name=f"Donor {i:02d}",
                blood_group="B+",
                city="Mardan",
                province="Khyber Pakhtunkhwa",
            )
    p1 = client.get("/donors?blood_group=B+&sort=name&page=1")
    p2 = client.get("/donors?blood_group=B+&sort=name&page=2")
    assert p1.status_code == 200 and p2.status_code == 200
    assert "Donor 00" in p1.get_data(as_text=True)
    assert "Donor 13" in p2.get_data(as_text=True)

    api = client.get("/api/cities?province=Khyber+Pakhtunkhwa")
    assert api.status_code == 200
    assert "Peshawar" in api.get_json()["cities"]


def test_stale_availability_expiration(app):
    with app.app_context():
        _, dp = make_donor(email="stale@example.com", availability=AVAILABILITY_AVAILABLE)
        dp.availability_updated_at = utc_now() - timedelta(days=45)
        db.session.commit()
        changed = expire_stale_availabilities(stale_days=30)
        assert changed == 1
        refreshed = db.session.get(DonorProfile, dp.id)
        assert refreshed.availability_status == AVAILABILITY_UNAVAILABLE
