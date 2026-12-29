"""Tests for notifications, admin workflows, moderation, analytics, CSV export, and audit logs."""

from __future__ import annotations

from app.extensions import db
from app.models.audit_log import AuditLog
from app.models.blood_request import BloodRequest
from app.models.report import Report
from app.models.user import User
from app.services.notification_service import create_notification
from app.utils.constants import (
    ACCOUNT_SUSPENDED,
    NOTIF_ACCOUNT_UPDATE,
    REQUEST_CANCELLED,
    ROLE_REQUESTER,
)
from app.utils.security import redact_sensitive
from tests.conftest import (
    get_csrf_token,
    login_as,
    logout,
    make_admin,
    make_donor,
    make_request,
    make_user,
)


def test_notification_ownership_and_mark_read(client, app):
    with app.app_context():
        u1 = make_user(email="n1@example.com", role=ROLE_REQUESTER)
        u2 = make_user(email="n2@example.com", role=ROLE_REQUESTER)
        n1 = create_notification(
            recipient_id=u1.id,
            title="Private Alert",
            message="Owned by user 1",
            notification_type=NOTIF_ACCOUNT_UPDATE,
            commit=True,
        )
        n1_id = n1.id
        create_notification(
            recipient_id=u2.id,
            title="User 2 Alert",
            message="Owned by user 2",
            notification_type=NOTIF_ACCOUNT_UPDATE,
            commit=True,
        )

    login_as(client, "n2@example.com")
    # Cannot mark or open another user's notification
    assert client.get(f"/notifications/{n1_id}/open").status_code == 404
    assert client.post(f"/notifications/{n1_id}/read", data={"csrf_token": get_csrf_token(client, "/notifications")}).status_code == 404
    assert client.get("/notifications/unread-json").get_json()["unread_count"] == 1
    client.post("/notifications/read-all", data={"csrf_token": get_csrf_token(client, "/notifications")})
    assert client.get("/notifications/unread-json").get_json()["unread_count"] == 0


def test_admin_suspend_moderate_report_analytics_and_csv(client, app):
    with app.app_context():
        admin = make_admin(email="boss@example.com")
        donor_user, _ = make_donor(email="target@example.com", blood_group="AB-", city="Quetta", province="Balochistan")
        req_user = make_user(email="requester@example.com", role=ROLE_REQUESTER)
        br = make_request(req_user, blood_group="AB-", city="Quetta", province="Balochistan")
        target_id = donor_user.id
        admin_id = admin.id
        br_id = br.id

    # User submits a moderation report
    login_as(client, "target@example.com")
    rep_resp = client.post(
        f"/requests/{br_id}/report",
        data={
            "csrf_token": get_csrf_token(client, f"/requests/{br_id}/report"),
            "category": "misleading_request",
            "description": "This blood request appears suspicious and needs admin verification.",
        },
        follow_redirects=True,
    )
    assert rep_resp.status_code == 200
    logout(client)

    with app.app_context():
        rep = Report.query.first()
        assert rep is not None
        rep_id = rep.id

    # Admin logs in and exercises every management screen
    login_as(client, "boss@example.com", password="AdminP@ss1")
    assert client.get("/admin/dashboard").status_code == 200
    assert client.get("/admin/users").status_code == 200
    assert client.get("/admin/donors").status_code == 200
    assert client.get("/admin/requests").status_code == 200
    assert client.get("/admin/donations").status_code == 200
    assert client.get("/admin/reports").status_code == 200
    assert client.get("/admin/analytics").status_code == 200
    assert client.get("/admin/audit-logs").status_code == 200
    assert client.get("/admin/settings").status_code == 200

    # Admin cannot suspend self
    t = get_csrf_token(client, f"/admin/users/{admin_id}")
    self_susp = client.post(
        f"/admin/users/{admin_id}/status",
        data={"csrf_token": t, "status": "suspended", "reason": "oops"},
        follow_redirects=True,
    )
    assert "cannot suspend" in self_susp.get_data(as_text=True).lower()

    # Admin suspends donor user -> logged in AuditLog
    client.post(
        f"/admin/users/{target_id}/status",
        data={"csrf_token": get_csrf_token(client, f"/admin/users/{target_id}"), "status": "suspended", "reason": "Policy violation"},
    )
    with app.app_context():
        assert db.session.get(User, target_id).account_status == ACCOUNT_SUSPENDED
        assert AuditLog.query.filter_by(action="user.suspended").count() == 1

    # Admin hides and cancels suspicious request with reason
    client.post(
        f"/admin/requests/{br_id}/moderate",
        data={"csrf_token": get_csrf_token(client, "/admin/requests"), "action": "hide"},
    )
    client.post(
        f"/admin/requests/{br_id}/moderate",
        data={"csrf_token": get_csrf_token(client, "/admin/requests"), "action": "cancel", "reason": "Confirmed fraudulent"},
    )
    with app.app_context():
        updated_br = db.session.get(BloodRequest, br_id)
        assert updated_br.moderated_hidden is True
        assert updated_br.status == REQUEST_CANCELLED

    # Admin resolves report
    client.post(
        f"/admin/reports/{rep_id}/resolve",
        data={"csrf_token": get_csrf_token(client, "/admin/reports"), "status": "resolved", "resolution_notes": "Request cancelled."},
    )
    with app.app_context():
        assert db.session.get(Report, rep_id).status == "resolved"

    # CSV export works
    csv_resp = client.get("/admin/analytics/export.csv?report=blood_groups")
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.content_type
    assert "AB-,1" in csv_resp.get_data(as_text=True)

    # Audit log redaction never stores plaintext passwords/tokens
    redacted = redact_sensitive({"password": "secret", "nested": {"recovery_token": "abc", "note": "ok"}})
    assert redacted["password"] == "[REDACTED]"
    assert redacted["nested"]["recovery_token"] == "[REDACTED]"
    assert redacted["nested"]["note"] == "ok"
