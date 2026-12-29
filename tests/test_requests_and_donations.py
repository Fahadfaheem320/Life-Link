"""Tests for blood request lifecycle, donor responses, privacy consent, and donation history."""

from __future__ import annotations

from datetime import date, timedelta

from app.extensions import db
from app.models.blood_request import BloodRequest, DonorResponse
from app.models.donation import DonationRecord
from app.models.donor import DonorProfile
from app.models.notification import Notification
from app.services.request_service import expire_outdated_requests
from app.utils.constants import (
    DONATION_COMPLETED,
    DONATION_SCHEDULED,
    REQUEST_CANCELLED,
    REQUEST_EXPIRED,
    REQUEST_IN_PROGRESS,
    REQUEST_PENDING,
    ROLE_REQUESTER,
    URGENCY_EMERGENCY,
)
from app.utils.security import utc_now
from tests.conftest import get_csrf_token, login_as, logout, make_donor, make_request, make_user


def test_create_request_validation_and_duplicate_prevention(client, app):
    with app.app_context():
        make_user(email="req@example.com", role=ROLE_REQUESTER)
        make_donor(email="match@example.com", blood_group="O-", city="Peshawar")

    login_as(client, "req@example.com")
    token = get_csrf_token(client, "/requester/requests/new")

    # Reject CNIC / phone in patient reference
    bad = client.post(
        "/requester/requests/new",
        data={
            "csrf_token": token,
            "patient_reference": "17301-1234567-1",
            "blood_group": "O-",
            "units_required": 2,
            "hospital_name": "LRH Hospital",
            "province": "Khyber Pakhtunkhwa",
            "city": "Peshawar",
            "urgency_level": URGENCY_EMERGENCY,
            "required_date": (date.today() + timedelta(days=1)).isoformat(),
            "is_public": "y",
        },
    )
    assert "CNIC" in bad.get_data(as_text=True)

    # Create valid request
    payload = {
        "csrf_token": get_csrf_token(client, "/requester/requests/new"),
        "patient_reference": "Patient A.K.",
        "blood_group": "O-",
        "units_required": 2,
        "hospital_name": "Lady Reading Hospital",
        "province": "Khyber Pakhtunkhwa",
        "city": "Peshawar",
        "urgency_level": URGENCY_EMERGENCY,
        "required_date": (date.today() + timedelta(days=1)).isoformat(),
        "additional_info": "Please report to blood bank counter 2.",
        "is_public": "y",
    }
    created = client.post("/requester/requests/new", data=payload, follow_redirects=False)
    assert created.status_code == 302
    assert "/requester/requests/" in created.headers["Location"]

    # Matching donor received notification
    with app.app_context():
        assert BloodRequest.query.count() == 1
        assert Notification.query.count() == 1

    # Duplicate active request redirected cleanly instead of creating second record
    payload["csrf_token"] = get_csrf_token(client, "/requester/requests/new")
    dup = client.post("/requester/requests/new", data=payload, follow_redirects=True)
    assert "already have an active request" in dup.get_data(as_text=True).lower()
    with app.app_context():
        assert BloodRequest.query.count() == 1


def test_accept_decline_withdraw_and_dual_confirmed_donation(client, app):
    with app.app_context():
        req_user = make_user(email="owner@example.com", role=ROLE_REQUESTER)
        donor_user, donor_profile = make_donor(
            email="helper@example.com",
            phone="+923007778899",
            blood_group="A+",
            city="Lahore",
            province="Punjab",
        )
        blood_req = make_request(
            req_user, blood_group="A+", city="Lahore", province="Punjab", hospital_name="Jinnah Hospital"
        )
        req_id = blood_req.id
        donor_id = donor_profile.id

    # Donor accepts WITHOUT contact sharing first -> phone hidden from requester
    login_as(client, "helper@example.com")
    t = get_csrf_token(client, f"/donor/requests/{req_id}")
    r_acc = client.post(
        f"/donor/requests/{req_id}/respond",
        data={
            "csrf_token": t,
            "action": "accept",
            "response_message": "Can come today",
        },
        follow_redirects=True,
    )
    assert r_acc.status_code == 200
    with app.app_context():
        br = db.session.get(BloodRequest, req_id)
        dp = db.session.get(DonorProfile, donor_id)
        assert br.status == REQUEST_IN_PROGRESS
        # Acceptance MUST NOT increment confirmed donation count!
        assert dp.total_confirmed_donations == 0

    logout(client)
    login_as(client, "owner@example.com")
    detail_private = client.get(f"/requester/requests/{req_id}").get_data(as_text=True)
    assert "+923007778899" not in detail_private

    # Donor re-submits with explicit contact sharing authorization
    logout(client)
    login_as(client, "helper@example.com")
    client.post(
        f"/donor/requests/{req_id}/respond",
        data={
            "csrf_token": get_csrf_token(client, f"/donor/requests/{req_id}"),
            "action": "accept",
            "response_message": "Sharing my phone now",
            "contact_sharing_authorized": "y",
        },
    )
    logout(client)

    # Requester now sees authorized phone and schedules donation
    login_as(client, "owner@example.com")
    detail_shared = client.get(f"/requester/requests/{req_id}").get_data(as_text=True)
    assert "+923007778899" in detail_shared

    sched_resp = client.post(
        f"/requester/requests/{req_id}/schedule-donation",
        data={
            "csrf_token": get_csrf_token(client, f"/requester/requests/{req_id}"),
            "donor_id": donor_id,
            "donation_date": date.today().isoformat(),
            "hospital_name": "Jinnah Hospital",
            "city": "Lahore",
        },
        follow_redirects=True,
    )
    assert sched_resp.status_code == 200
    with app.app_context():
        don = DonationRecord.query.filter_by(blood_request_id=req_id, donor_id=donor_id).first()
        assert don is not None
        assert don.status == DONATION_SCHEDULED
        don_id = don.id
        assert db.session.get(DonorProfile, donor_id).total_confirmed_donations == 0

    # Requester tries scheduling duplicate -> rejected nicely
    dup_sched = client.post(
        f"/requester/requests/{req_id}/schedule-donation",
        data={
            "csrf_token": get_csrf_token(client, f"/requester/requests/{req_id}"),
            "donor_id": donor_id,
            "donation_date": date.today().isoformat(),
            "hospital_name": "Jinnah Hospital",
        },
        follow_redirects=True,
    )
    assert "already exists" in dup_sched.get_data(as_text=True).lower()

    # Requester confirms completion -> still scheduled until donor confirms
    client.post(
        f"/requester/donations/{don_id}/confirm",
        data={"csrf_token": get_csrf_token(client, f"/requester/requests/{req_id}")},
    )
    with app.app_context():
        assert db.session.get(DonationRecord, don_id).status == DONATION_SCHEDULED
        assert db.session.get(DonorProfile, donor_id).total_confirmed_donations == 0

    # Donor confirms -> NOW completed and count becomes 1
    logout(client)
    login_as(client, "helper@example.com")
    client.post(
        f"/donor/donations/{don_id}/confirm",
        data={"csrf_token": get_csrf_token(client, "/donor/donations")},
    )
    with app.app_context():
        assert db.session.get(DonationRecord, don_id).status == DONATION_COMPLETED
        assert db.session.get(DonorProfile, donor_id).total_confirmed_donations == 1


def test_withdraw_decline_cancel_expire_and_ownership(client, app):
    with app.app_context():
        r1 = make_user(email="r_owner@example.com", role=ROLE_REQUESTER)
        make_user(email="r_other@example.com", role=ROLE_REQUESTER)
        make_donor(email="d_test@example.com", blood_group="B+")
        br = make_request(r1, blood_group="B+")
        br_expired = make_request(r1, blood_group="B+", expires_at=utc_now() - timedelta(hours=1))
        br_id = br.id
        exp_id = br_expired.id

    # Other requester cannot view/cancel r1's private dashboard request page
    login_as(client, "r_other@example.com")
    assert client.get(f"/requester/requests/{br_id}").status_code == 404
    assert client.post(f"/requester/requests/{br_id}/cancel", data={"csrf_token": get_csrf_token(client, "/requester/dashboard")}).status_code == 404
    logout(client)

    # Donor accepts then withdraws -> request returns to pending
    login_as(client, "d_test@example.com")
    client.post(
        f"/donor/requests/{br_id}/respond",
        data={"csrf_token": get_csrf_token(client, f"/donor/requests/{br_id}"), "action": "accept"},
    )
    client.post(
        f"/donor/requests/{br_id}/respond",
        data={"csrf_token": get_csrf_token(client, f"/donor/requests/{br_id}"), "action": "withdraw"},
    )
    with app.app_context():
        assert db.session.get(BloodRequest, br_id).status == REQUEST_PENDING
        resp_obj = DonorResponse.query.filter_by(blood_request_id=br_id).first()
        assert resp_obj.status == "withdrawn"

    # Donor can now decline
    client.post(
        f"/donor/requests/{br_id}/respond",
        data={"csrf_token": get_csrf_token(client, f"/donor/requests/{br_id}"), "action": "decline"},
    )
    with app.app_context():
        assert DonorResponse.query.filter_by(blood_request_id=br_id).first().status == "declined"
    logout(client)

    # Owner cancels active request
    login_as(client, "r_owner@example.com")
    client.post(
        f"/requester/requests/{br_id}/cancel",
        data={"csrf_token": get_csrf_token(client, f"/requester/requests/{br_id}"), "reason": "No longer needed"},
    )
    with app.app_context():
        assert db.session.get(BloodRequest, br_id).status == REQUEST_CANCELLED
        # Expire overdue request via service
        expired_count = expire_outdated_requests()
        assert expired_count == 1
        assert db.session.get(BloodRequest, exp_id).status == REQUEST_EXPIRED
        assert db.session.get(BloodRequest, exp_id).is_active is False
