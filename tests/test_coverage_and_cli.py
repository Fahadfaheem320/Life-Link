"""Comprehensive workflow tests covering CLI commands, settings, direct requests, corrections, and analytics."""

from __future__ import annotations

from datetime import date, timedelta

from app.extensions import db
from app.models.audit_log import AuditLog
from app.models.blood_request import BloodRequest, DonorResponse
from app.models.donation import DonationRecord
from app.models.donor import DonorProfile
from app.models.user import User
from app.services.integrations import UnconfiguredEmailChannel, UnconfiguredSMSChannel
from app.services.notification_service import create_notification
from app.utils.constants import (
    ACCOUNT_DEACTIVATED,
    ACCOUNT_DELETION_REQUESTED,
    DONATION_CANCELLED,
    DONATION_COMPLETED,
    DONATION_SCHEDULED,
    NOTIF_DONATION_CONFIRMED,
    NOTIF_NEW_REQUEST,
    REQUEST_FULFILLED,
    ROLE_ADMIN,
    ROLE_REQUESTER,
    URGENCY_URGENT,
    VISIBILITY_HIDDEN,
    VISIBILITY_REGISTERED,
)
from app.utils.validators import (
    contains_sensitive_identifier,
    is_valid_blood_group,
    is_valid_city,
    is_valid_province,
    normalize_phone,
    validate_email_address,
    validate_password_strength,
)
from tests.conftest import (
    get_csrf_token,
    login_as,
    logout,
    make_admin,
    make_donor,
    make_request,
    make_user,
)


def test_donor_scopes_profile_settings_and_deactivation(client, app):
    with app.app_context():
        req_user = make_user(email="r_scopes@example.com", role=ROLE_REQUESTER)
        donor_user, dp = make_donor(email="d_scopes@example.com", blood_group="A-", city="Abbottabad")
        br = make_request(req_user, blood_group="A-", city="Abbottabad", urgency=URGENCY_URGENT)
        br_other = make_request(req_user, blood_group="B+", city="Karachi", province="Sindh")
        don = DonationRecord(
            donor_id=dp.id,
            blood_request_id=br.id,
            donation_date=date.today(),
            hospital_name="Ayub Teaching Hospital",
            city="Abbottabad",
            status=DONATION_SCHEDULED,
            created_by_id=req_user.id,
        )
        db.session.add(don)
        db.session.commit()
        don_id = don.id
        br_id = br.id
        other_id = br_other.id
        dp_id = dp.id
        d_uid = donor_user.id

    login_as(client, "d_scopes@example.com")
    assert client.get("/donor/profile").status_code == 200
    assert client.get("/donor/requests?scope=matching").status_code == 200
    assert client.get("/donor/requests?scope=all").status_code == 200
    assert client.get("/donor/requests?scope=responded").status_code == 200
    assert client.get(f"/requests/{br_id}").status_code == 302
    assert client.get("/donor/notifications").status_code == 302
    assert client.get("/donor/donations?status=scheduled").status_code == 200
    assert client.get(f"/donors/{dp_id}").status_code == 200

    # Cancel scheduled donation as donor
    cancel_resp = client.post(
        f"/donor/donations/{don_id}/cancel",
        data={"csrf_token": get_csrf_token(client, "/donor/donations"), "reason": "Travel conflict"},
        follow_redirects=True,
    )
    assert cancel_resp.status_code == 200
    with app.app_context():
        assert db.session.get(DonationRecord, don_id).status == DONATION_CANCELLED

    # Check report user flow from another request/user
    rep_user_resp = client.post(
        f"/users/{d_uid}/report",
        data={
            "csrf_token": get_csrf_token(client, f"/donors/{dp_id}"),
            "category": "spam",
            "description": "Self-report should 404 for own account verification test.",
        },
    )
    assert rep_user_resp.status_code == 404
    assert client.get(f"/donor/requests/{other_id}").status_code == 200

    # Update privacy settings
    priv_resp = client.post(
        "/donor/settings",
        data={
            "csrf_token": get_csrf_token(client, "/donor/settings"),
            "form_name": "privacy",
            "privacy-profile_visibility": VISIBILITY_REGISTERED,
            "privacy-contact_sharing_consent": "y",
            "privacy-show_donation_count": "y",
        },
        follow_redirects=True,
    )
    assert "privacy preferences saved" in priv_resp.get_data(as_text=True).lower()

    # Deactivate account logs user out and marks unavailable
    client.post(
        "/donor/settings",
        data={
            "csrf_token": get_csrf_token(client, "/donor/settings"),
            "form_name": "deactivate",
            "deactivate-reason": "Taking a break",
            "deactivate-current_password": "StrongP@ss1",
        },
    )
    with app.app_context():
        assert db.session.get(User, d_uid).account_status == ACCOUNT_DEACTIVATED
        assert db.session.get(DonorProfile, dp_id).availability_status == "unavailable"


def test_donor_deletion_request_and_public_donor_visibility(client, app):
    with app.app_context():
        _, dp_hidden = make_donor(email="hid_prof@example.com", visibility=VISIBILITY_HIDDEN)
        donor_del, _ = make_donor(email="del_donor@example.com")
        req_u = make_user(email="rep_target@example.com", role=ROLE_REQUESTER)
        hid_id = dp_hidden.id
        del_id = donor_del.id
        target_uid = req_u.id

    assert client.get(f"/donors/{hid_id}").status_code == 404

    login_as(client, "del_donor@example.com")
    # Report another user works cleanly
    rep_resp = client.post(
        f"/users/{target_uid}/report",
        data={
            "csrf_token": get_csrf_token(client, f"/users/{target_uid}/report"),
            "category": "harassment",
            "description": "Reporting inappropriate messages received regarding a blood request.",
        },
        follow_redirects=True,
    )
    assert rep_resp.status_code == 200

    # Deletion request workflow
    client.post(
        "/donor/settings",
        data={
            "csrf_token": get_csrf_token(client, "/donor/settings"),
            "form_name": "delete",
            "delete-reason": "Leaving platform",
            "delete-current_password": "StrongP@ss1",
        },
    )
    with app.app_context():
        assert db.session.get(User, del_id).account_status == ACCOUNT_DELETION_REQUESTED


def test_requester_direct_request_edit_fulfill_responses_and_settings(client, app):
    with app.app_context():
        r_user = make_user(email="req_flow@example.com", role=ROLE_REQUESTER)
        _, dp = make_donor(email="direct_d@example.com", blood_group="AB+", city="Multan", province="Punjab")
        br_priv = make_request(r_user, blood_group="AB+", city="Multan", province="Punjab", is_public=False)
        dp_id = dp.id
        r_uid = r_user.id
        priv_id = br_priv.id

    # Guest cannot view private request
    assert client.get(f"/requests/{priv_id}").status_code == 404

    login_as(client, "req_flow@example.com")
    assert client.get("/requester/dashboard").status_code == 200
    assert client.get("/requester/my_requests" if False else "/requester/requests").status_code == 200
    assert client.get("/requester/responses?status=pending").status_code == 200
    assert client.get("/requester/notifications").status_code == 302
    assert client.get(f"/requests/{priv_id}").status_code == 302

    # Direct blood request to donor_id
    token = get_csrf_token(client, f"/requester/requests/new?donor_id={dp_id}")
    resp = client.post(
        f"/requester/requests/new?donor_id={dp_id}",
        data={
            "csrf_token": token,
            "target_donor_id": dp_id,
            "patient_reference": "Ward 2-A",
            "blood_group": "AB+",
            "units_required": 1,
            "hospital_name": "Nishtar Hospital",
            "province": "Punjab",
            "city": "Multan",
            "urgency_level": "urgent",
            "required_date": (date.today() + timedelta(days=2)).isoformat(),
            "additional_info": "Coordinate with blood bank reception.",
            "is_public": "y",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302
    new_req_id = int(resp.headers["Location"].rstrip("/").split("/")[-1])

    with app.app_context():
        assert DonorResponse.query.filter_by(blood_request_id=new_req_id, donor_id=dp_id, is_direct_request=True).count() == 1

    # Edit request
    edit_resp = client.post(
        f"/requester/requests/{new_req_id}/edit",
        data={
            "csrf_token": get_csrf_token(client, f"/requester/requests/{new_req_id}/edit"),
            "patient_reference": "Ward 2-B",
            "blood_group": "AB+",
            "units_required": 2,
            "hospital_name": "Nishtar Hospital",
            "province": "Punjab",
            "city": "Multan",
            "urgency_level": "urgent",
            "required_date": (date.today() + timedelta(days=3)).isoformat(),
            "is_public": "y",
        },
        follow_redirects=True,
    )
    assert edit_resp.status_code == 200
    assert "Ward 2-B" in edit_resp.get_data(as_text=True)

    # Fulfill request
    client.post(
        f"/requester/requests/{new_req_id}/fulfill",
        data={"csrf_token": get_csrf_token(client, f"/requester/requests/{new_req_id}")},
    )
    with app.app_context():
        assert db.session.get(BloodRequest, new_req_id).status == REQUEST_FULFILLED

    # Update requester profile & deactivate
    client.post(
        "/requester/settings",
        data={
            "csrf_token": get_csrf_token(client, "/requester/settings"),
            "form_name": "profile",
            "profile-full_name": "Updated Requester",
            "profile-phone": "+923004445566",
        },
    )
    client.post(
        "/requester/settings",
        data={
            "csrf_token": get_csrf_token(client, "/requester/settings"),
            "form_name": "deactivate",
            "deactivate-current_password": "StrongP@ss1",
        },
    )
    with app.app_context():
        u = db.session.get(User, r_uid)
        assert u.full_name == "Updated Requester"
        assert u.account_status == ACCOUNT_DEACTIVATED


def test_admin_recovery_token_donation_correction_filters_and_csvs(client, app):
    with app.app_context():
        make_admin(email="super@example.com")
        donor_user, dp = make_donor(email="corr_d@example.com", blood_group="O+", city="Karachi", province="Sindh")
        req_u = make_user(email="corr_r@example.com", role=ROLE_REQUESTER)
        br = make_request(req_u, blood_group="O+", city="Karachi", province="Sindh")
        don = DonationRecord(
            donor_id=dp.id,
            blood_request_id=br.id,
            donation_date=date.today(),
            hospital_name="AKUH",
            city="Karachi",
            status=DONATION_SCHEDULED,
        )
        db.session.add(don)
        db.session.commit()
        n = create_notification(
            recipient_id=donor_user.id,
            title="Test",
            message="Msg",
            notification_type=NOTIF_NEW_REQUEST,
            entity_type="blood_request",
            entity_id=br.id,
            commit=True,
        )
        don_id, d_uid, dp_id, br_id, n_id = don.id, donor_user.id, dp.id, br.id, n.id

    # Guest public request detail works
    assert client.get(f"/requests/{br_id}").status_code == 200

    # Donor opens notification + AJAX mark read
    login_as(client, "corr_d@example.com")
    assert client.get(f"/notifications/{n_id}/open").status_code == 302
    ajax = client.post(
        f"/notifications/{n_id}/read",
        data={"csrf_token": get_csrf_token(client, "/notifications")},
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert ajax.status_code == 200 and ajax.get_json()["ok"] is True
    logout(client)

    # Admin filters, recovery token, donation correction, CSV exports, settings
    login_as(client, "super@example.com", password="AdminP@ss1")
    rec_token_page = client.post(
        f"/admin/users/{d_uid}/recovery-token",
        data={"csrf_token": get_csrf_token(client, f"/admin/users/{d_uid}")},
    )
    assert rec_token_page.status_code == 200
    assert "/auth/reset-password/" in rec_token_page.get_data(as_text=True)

    # Audited donation correction -> completed increments donor count!
    client.post(
        f"/admin/donations/{don_id}/correct",
        data={
            "csrf_token": get_csrf_token(client, "/admin/donations"),
            "status": DONATION_COMPLETED,
            "donation_date": date.today().isoformat(),
            "hospital_name": "AKUH Karachi",
            "notes": "Verified hospital slip",
        },
    )
    with app.app_context():
        assert db.session.get(DonorProfile, dp_id).total_confirmed_donations == 1
        assert AuditLog.query.filter_by(action="donation.admin_correct").count() == 1

    # Filter views & date-filtered analytics
    today_str = date.today().isoformat()
    assert client.get("/admin/users?q=corr&role=donor&status=active").status_code == 200
    assert client.get("/admin/donors?blood_group=O+&availability=available&city=Karachi").status_code == 200
    assert client.get("/admin/requests?q=AKUH&status=pending&urgency=normal").status_code == 200
    assert client.get(f"/admin/donations?q=AKUH&status=completed&date_from={today_str}&date_to={today_str}").status_code == 200
    assert client.get(f"/admin/analytics?start_date={today_str}&end_date={today_str}&months=12").status_code == 200
    assert client.get("/admin/audit-logs?action=donation&entity_type=donation_record").status_code == 200

    for rep in ("requests_summary", "donations_monthly", "donors_by_city"):
        r = client.get(f"/admin/analytics/export.csv?report={rep}&start_date={today_str}&end_date={today_str}")
        assert r.status_code == 200 and "text/csv" in r.content_type

    # Admin settings profile update
    s_resp = client.post(
        "/admin/settings",
        data={
            "csrf_token": get_csrf_token(client, "/admin/settings"),
            "full_name": "Primary Admin",
            "phone": "+923009998877",
        },
        follow_redirects=True,
    )
    assert "updated" in s_resp.get_data(as_text=True).lower()

    # Check additional notification URLs for admin
    with app.app_context():
        admin_u = User.query.filter_by(email="super@example.com").first()
        n_don = create_notification(
            recipient_id=admin_u.id,
            title="Don",
            message="Msg",
            notification_type=NOTIF_DONATION_CONFIRMED,
            entity_type="donation",
            entity_id=don_id,
            commit=True,
        )
        n_don_id = n_don.id
    assert "/admin/donations" in client.get(f"/notifications/{n_don_id}/open").headers["Location"]


def test_cli_commands_and_search_sorts(app, client, monkeypatch):
    runner = app.test_cli_runner()

    # create-admin CLI via env password
    monkeypatch.setenv("TEST_ADMIN_PW", "AdminCli!2026")
    res = runner.invoke(
        args=[
            "create-admin",
            "--name",
            "CLI Admin",
            "--email",
            "cli.admin@example.com",
            "--phone",
            "+923001234560",
            "--password-env",
            "TEST_ADMIN_PW",
        ]
    )
    assert res.exit_code == 0, res.output
    with app.app_context():
        assert User.query.filter_by(email="cli.admin@example.com", role=ROLE_ADMIN).count() == 1

    # seed-demo refuses without flag & works with flag + env password
    refuse = runner.invoke(args=["seed-demo"])
    assert refuse.exit_code != 0
    monkeypatch.setenv("LIFELINK_DEMO_PASSWORD", "DemoSafe!2026")
    seeded = runner.invoke(args=["seed-demo", "--confirm-fictional"])
    assert seeded.exit_code == 0, seeded.output

    # Search sorting branches
    assert client.get("/donors?sort=available_first").status_code == 200
    assert client.get("/donors?sort=donations").status_code == 200
    assert client.get("/donors?sort=name&q=Ayesha").status_code == 200

    # Maintenance CLIs
    assert runner.invoke(args=["expire-requests"]).exit_code == 0
    assert runner.invoke(args=["expire-availability", "--days", "30"]).exit_code == 0


def test_integrations_and_validators():
    email_ch = UnconfiguredEmailChannel()
    sms_ch = UnconfiguredSMSChannel()
    assert email_ch.is_configured() is False
    assert sms_ch.is_configured() is False
    assert email_ch.send("a@example.com", "s", "b").delivered is False
    assert sms_ch.send("+923001234567", "s", "b").delivered is False

    assert validate_email_address("")[0] is False
    assert validate_email_address("not-an-email")[0] is False
    assert normalize_phone("+92 300-123 4567") == "+923001234567"
    assert normalize_phone("0300-1234567") == "03001234567"
    assert is_valid_city("X") is False
    assert is_valid_blood_group("O+") is True
    assert is_valid_blood_group("Z+") is False
    assert is_valid_province("Punjab") is True
    assert is_valid_province("Unknown") is False
    assert contains_sensitive_identifier("contact me at a@example.com") == "email addresses"
    assert contains_sensitive_identifier("call 03001234567 now") == "phone numbers or long ID numbers"
    assert len(validate_password_strength("alllower1!")) >= 1
    assert len(validate_password_strength("ALLUPPER1!")) >= 1
    assert len(validate_password_strength("NoDigits!!")) >= 1
    assert len(validate_password_strength("NoSymbol123")) >= 1
