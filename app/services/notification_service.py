"""In-app notification service with strict ownership checks and safe link resolution."""

from __future__ import annotations

from flask import url_for

from app.extensions import db
from app.models.notification import Notification
from app.models.user import User
from app.utils.constants import ROLE_ADMIN, ROLE_DONOR, ROLE_REQUESTER
from app.utils.security import utc_now


def create_notification(
    *,
    recipient_id: int,
    title: str,
    message: str,
    notification_type: str,
    entity_type: str | None = None,
    entity_id: int | None = None,
    entity_ref: str | None = None,
    commit: bool = False,
) -> Notification:
    """Create a persistent in-app notification for a single recipient."""
    notif = Notification(
        recipient_id=recipient_id,
        title=title[:140],
        message=message[:500],
        notification_type=notification_type[:40],
        entity_type=entity_type[:40] if entity_type else None,
        entity_id=entity_id,
        entity_ref=entity_ref[:64] if entity_ref else None,
    )
    db.session.add(notif)
    if commit:
        db.session.commit()
    return notif


def get_unread_count(user_id: int) -> int:
    return (
        db.session.query(Notification.id)
        .filter(Notification.recipient_id == user_id, Notification.is_read.is_(False))
        .count()
    )


def get_recent_notifications(user_id: int, limit: int = 6) -> list[Notification]:
    return (
        Notification.query.filter_by(recipient_id=user_id)
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(limit)
        .all()
    )


def get_paginated_notifications(
    user_id: int, *, page: int = 1, per_page: int = 15, unread_only: bool = False
):
    query = Notification.query.filter_by(recipient_id=user_id)
    if unread_only:
        query = query.filter(Notification.is_read.is_(False))
    return query.order_by(Notification.created_at.desc(), Notification.id.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )


def mark_as_read(notification_id: int, user_id: int) -> Notification | None:
    """Mark a notification as read only if owned by user_id."""
    notif = Notification.query.filter_by(id=notification_id, recipient_id=user_id).first()
    if notif is None:
        return None
    if not notif.is_read:
        notif.is_read = True
        notif.read_at = utc_now()
        db.session.commit()
    return notif


def mark_all_as_read(user_id: int) -> int:
    """Mark all unread notifications owned by user_id as read."""
    now = utc_now()
    updated = (
        Notification.query.filter(
            Notification.recipient_id == user_id, Notification.is_read.is_(False)
        ).update({"is_read": True, "read_at": now}, synchronize_session=False)
    )
    db.session.commit()
    return int(updated)


def resolve_notification_url(notif: Notification, user: User) -> str:
    """Resolve an authorized internal link for a notification using whitelisted endpoints."""
    if notif.entity_type == "blood_request" and notif.entity_id:
        if user.role == ROLE_DONOR:
            return url_for("donor.request_detail", request_id=notif.entity_id)
        if user.role == ROLE_REQUESTER:
            return url_for("requester.request_detail", request_id=notif.entity_id)
        if user.role == ROLE_ADMIN:
            return url_for("admin.requests_list")
    if notif.entity_type == "donation" and notif.entity_id:
        if user.role == ROLE_DONOR:
            return url_for("donor.donations")
        if user.role == ROLE_REQUESTER:
            return url_for("requester.responses")
        if user.role == ROLE_ADMIN:
            return url_for("admin.donations_list")
    if notif.entity_type == "donor_profile":
        if user.role == ROLE_DONOR:
            return url_for("donor.profile")
    if notif.entity_type == "account":
        if user.role == ROLE_DONOR:
            return url_for("donor.settings")
        if user.role == ROLE_REQUESTER:
            return url_for("requester.settings")
        if user.role == ROLE_ADMIN:
            return url_for("admin.settings")
    if notif.entity_type == "report" and user.role == ROLE_ADMIN:
        return url_for("admin.reports_list")
    return url_for("notifications.index")
