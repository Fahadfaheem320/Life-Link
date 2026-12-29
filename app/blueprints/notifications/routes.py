"""In-app notification center routes with strict ownership enforcement."""

from __future__ import annotations

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user

from app.services.notification_service import (
    get_paginated_notifications,
    get_recent_notifications,
    get_unread_count,
    mark_all_as_read,
    mark_as_read,
    resolve_notification_url,
)
from app.utils.decorators import active_account_required

notifications_bp = Blueprint("notifications", __name__)


@notifications_bp.route("")
@notifications_bp.route("/")
@active_account_required
def index():
    """Paginated notification center for the authenticated user."""
    page = request.args.get("page", 1, type=int) or 1
    unread_only = request.args.get("unread") == "1"
    pagination = get_paginated_notifications(
        current_user.id, page=page, per_page=15, unread_only=unread_only
    )
    return render_template(
        "notifications/index.html",
        pagination=pagination,
        notifications=pagination.items,
        unread_only=unread_only,
    )


@notifications_bp.route("/unread-json")
@active_account_required
def unread_json():
    """JSON payload for header notification dropdown."""
    items = get_recent_notifications(current_user.id, limit=6)
    return jsonify(
        {
            "unread_count": get_unread_count(current_user.id),
            "items": [
                {
                    "id": n.id,
                    "title": n.title,
                    "message": n.message,
                    "is_read": n.is_read,
                    "open_url": url_for("notifications.open_notification", notification_id=n.id),
                    "created_at": n.created_at.isoformat(),
                }
                for n in items
            ],
        }
    )


@notifications_bp.route("/<int:notification_id>/open")
@active_account_required
def open_notification(notification_id: int):
    """Mark an owned notification as read and redirect to its authorized resource."""
    notif = mark_as_read(notification_id, current_user.id)
    if notif is None:
        abort(404)
    return redirect(resolve_notification_url(notif, current_user))


@notifications_bp.route("/<int:notification_id>/read", methods=["POST"])
@active_account_required
def mark_read(notification_id: int):
    notif = mark_as_read(notification_id, current_user.id)
    if notif is None:
        abort(404)
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"ok": True, "unread_count": get_unread_count(current_user.id)})
    flash("Notification marked as read.", "success")
    return redirect(url_for("notifications.index"))


@notifications_bp.route("/read-all", methods=["POST"])
@active_account_required
def read_all():
    count = mark_all_as_read(current_user.id)
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"ok": True, "marked": count, "unread_count": 0})
    flash(f"Marked {count} notification(s) as read.", "success")
    return redirect(url_for("notifications.index"))
