"""Administrator panel routes: management, moderation, analytics, CSV exports, and audit logs."""

from __future__ import annotations

from datetime import date, timedelta

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user
from sqlalchemy import func, or_
from sqlalchemy.orm import joinedload

from app.extensions import db
from app.models.audit_log import AuditLog
from app.models.blood_request import BloodRequest
from app.models.donation import DonationRecord
from app.models.donor import DonorProfile
from app.models.report import Report
from app.models.user import User
from app.services.analytics_service import (
    build_analytics_csv,
    get_admin_overview_stats,
    get_analytics_payload,
)
from app.services.donation_service import admin_correct_donation
from app.services.notification_service import create_notification
from app.services.request_service import transition_request_status
from app.utils.constants import (
    ACCOUNT_ACTIVE,
    ACCOUNT_STATUS_LABELS,
    ACCOUNT_STATUSES,
    ACCOUNT_SUSPENDED,
    AVAILABILITY_AVAILABLE,
    AVAILABILITY_UNAVAILABLE,
    BLOOD_GROUPS,
    DONATION_STATUSES,
    NOTIF_ADMIN_ACTION,
    REPORT_PENDING,
    REPORT_STATUSES,
    REQUEST_CANCELLED,
    REQUEST_STATUSES,
    ROLE_ADMIN,
    URGENCY_LEVELS,
    USER_ROLES,
)
from app.utils.decorators import admin_required
from app.utils.security import generate_secure_token, hash_token, log_audit_event, utc_now
from app.utils.validators import is_valid_phone

admin_bp = Blueprint("admin", __name__)


def _parse_iso_date(raw: str | None) -> date | None:
    if not raw:
        return None
    try:
        return date.fromisoformat(raw.strip())
    except ValueError:
        return None


@admin_bp.route("/dashboard")
@admin_required
def dashboard():
    stats = get_admin_overview_stats()
    analytics = get_analytics_payload(months=6)
    recent_users = User.query.order_by(User.created_at.desc()).limit(6).all()
    recent_requests = BloodRequest.query.order_by(BloodRequest.created_at.desc()).limit(6).all()
    recent_donations = (
        DonationRecord.query.options(joinedload(DonationRecord.donor).joinedload(DonorProfile.user))
        .order_by(DonationRecord.created_at.desc())
        .limit(6)
        .all()
    )
    pending_reports = (
        Report.query.options(joinedload(Report.reporter), joinedload(Report.target_request))
        .filter_by(status=REPORT_PENDING)
        .order_by(Report.created_at.desc())
        .limit(6)
        .all()
    )
    return render_template(
        "admin/dashboard.html",
        stats=stats,
        analytics=analytics,
        recent_users=recent_users,
        recent_requests=recent_requests,
        recent_donations=recent_donations,
        pending_reports=pending_reports,
    )


@admin_bp.route("/users")
@admin_required
def users_list():
    q = (request.args.get("q") or "").strip()
    role = (request.args.get("role") or "").strip().lower()
    status = (request.args.get("status") or "").strip().lower()
    page = request.args.get("page", 1, type=int) or 1

    query = User.query
    if q:
        needle = f"%{q.lower()}%"
        query = query.filter(
            or_(func.lower(User.full_name).like(needle), func.lower(User.email).like(needle))
        )
    if role in USER_ROLES:
        query = query.filter_by(role=role)
    if status in ACCOUNT_STATUSES:
        query = query.filter_by(account_status=status)

    pagination = query.order_by(User.created_at.desc()).paginate(page=page, per_page=15, error_out=False)
    return render_template(
        "admin/users.html",
        pagination=pagination,
        users=pagination.items,
        filters={"q": q, "role": role, "status": status},
        roles=USER_ROLES,
        statuses=ACCOUNT_STATUSES,
        status_labels=ACCOUNT_STATUS_LABELS,
    )


@admin_bp.route("/users/<int:user_id>")
@admin_required
def user_detail(user_id: int):
    user = db.session.get(User, user_id)
    if user is None:
        abort(404)
    request_count = BloodRequest.query.filter_by(requester_id=user.id).count()
    reports_against = Report.query.filter_by(target_user_id=user.id).order_by(Report.created_at.desc()).all()
    recent_audit = (
        AuditLog.query.filter_by(entity_type="user", entity_id=str(user.id))
        .order_by(AuditLog.created_at.desc())
        .limit(10)
        .all()
    )
    return render_template(
        "admin/user_detail.html",
        target=user,
        request_count=request_count,
        reports_against=reports_against,
        recent_audit=recent_audit,
        status_labels=ACCOUNT_STATUS_LABELS,
    )


@admin_bp.route("/users/<int:user_id>/status", methods=["POST"])
@admin_required
def update_user_status(user_id: int):
    target = db.session.get(User, user_id)
    if target is None:
        abort(404)
    new_status = (request.form.get("status") or "").strip().lower()
    reason = (request.form.get("reason") or "").strip()[:300]

    if new_status not in (ACCOUNT_ACTIVE, ACCOUNT_SUSPENDED):
        flash("Invalid status transition requested.", "danger")
        return redirect(url_for("admin.user_detail", user_id=target.id))
    if target.id == current_user.id:
        flash("You cannot suspend or modify your own administrator account status.", "warning")
        return redirect(url_for("admin.user_detail", user_id=target.id))
    if target.role == ROLE_ADMIN:
        flash("Administrator accounts are protected from panel status suspension. Use authorized server CLI procedures if needed.", "warning")
        return redirect(url_for("admin.user_detail", user_id=target.id))

    old_status = target.account_status
    target.account_status = new_status
    if new_status == ACCOUNT_SUSPENDED:
        target.deactivation_reason = reason or "Suspended by administrator"
        if target.donor_profile:
            target.donor_profile.availability_status = AVAILABILITY_UNAVAILABLE
        action_name = "user.suspended"
        notif_title = "Account suspended"
        notif_msg = f"Your account was suspended by an administrator. Reason: {target.deactivation_reason}"
    else:
        target.deactivation_reason = None
        action_name = "user.restored"
        notif_title = "Account restored"
        notif_msg = "Your account has been activated/restored by an administrator."

    create_notification(
        recipient_id=target.id,
        title=notif_title,
        message=notif_msg,
        notification_type=NOTIF_ADMIN_ACTION,
        entity_type="account",
        entity_id=target.id,
    )
    log_audit_event(
        action=action_name,
        entity_type="user",
        entity_id=target.id,
        summary=f"Changed user #{target.id} status {old_status} -> {new_status}",
        actor_id=current_user.id,
        details={"reason": reason, "before": old_status, "after": new_status},
    )
    db.session.commit()
    flash(f"User status updated to {ACCOUNT_STATUS_LABELS.get(new_status, new_status)}.", "success")
    return redirect(url_for("admin.user_detail", user_id=target.id))


@admin_bp.route("/users/<int:user_id>/recovery-token", methods=["POST"])
@admin_required
def issue_recovery_token(user_id: int):
    """Generate a single-use recovery URL for out-of-band delivery (no fake email sending)."""
    target = db.session.get(User, user_id)
    if target is None:
        abort(404)
    if target.role == ROLE_ADMIN and target.id != current_user.id:
        flash("Cannot issue recovery tokens for another administrator account.", "warning")
        return redirect(url_for("admin.user_detail", user_id=target.id))

    hours = int(current_app.config.get("RECOVERY_TOKEN_EXPIRY_HOURS", 24))
    raw_token = generate_secure_token(32)
    target.recovery_token_hash = hash_token(raw_token)
    target.recovery_token_expires_at = utc_now() + timedelta(hours=hours)
    log_audit_event(
        action="auth.recovery_token_issued",
        entity_type="user",
        entity_id=target.id,
        summary=f"Issued single-use {hours}h recovery token for user #{target.id}",
        actor_id=current_user.id,
    )
    db.session.commit()

    reset_url = url_for("auth.reset_password", token=raw_token, _external=True)
    return render_template(
        "admin/recovery_token_issued.html",
        target=target,
        reset_url=reset_url,
        hours=hours,
    )


@admin_bp.route("/donors")
@admin_required
def donors_list():
    blood_group = (request.args.get("blood_group") or "").strip().upper()
    availability = (request.args.get("availability") or "").strip().lower()
    city = (request.args.get("city") or "").strip()
    page = request.args.get("page", 1, type=int) or 1

    query = DonorProfile.query.join(User, DonorProfile.user_id == User.id).options(
        joinedload(DonorProfile.user)
    )
    if blood_group in BLOOD_GROUPS:
        query = query.filter(DonorProfile.blood_group == blood_group)
    if availability in (AVAILABILITY_AVAILABLE, AVAILABILITY_UNAVAILABLE):
        query = query.filter(DonorProfile.availability_status == availability)
    if city:
        query = query.filter(func.lower(DonorProfile.city).contains(city.lower()))

    pagination = query.order_by(DonorProfile.availability_updated_at.desc()).paginate(
        page=page, per_page=15, error_out=False
    )
    summary = {
        "total": DonorProfile.query.count(),
        "available": DonorProfile.query.join(User).filter(
            User.account_status == ACCOUNT_ACTIVE,
            DonorProfile.availability_status == AVAILABILITY_AVAILABLE,
        ).count(),
        "unavailable": DonorProfile.query.filter_by(
            availability_status=AVAILABILITY_UNAVAILABLE
        ).count(),
    }
    return render_template(
        "admin/donors.html",
        pagination=pagination,
        donors=pagination.items,
        summary=summary,
        filters={"blood_group": blood_group, "availability": availability, "city": city},
    )


@admin_bp.route("/requests")
@admin_required
def requests_list():
    q = (request.args.get("q") or "").strip()
    status = (request.args.get("status") or "").strip().lower()
    urgency = (request.args.get("urgency") or "").strip().lower()
    page = request.args.get("page", 1, type=int) or 1

    query = BloodRequest.query.options(joinedload(BloodRequest.requester))
    if q:
        needle = f"%{q.lower()}%"
        query = query.filter(
            or_(
                func.lower(BloodRequest.reference_code).like(needle),
                func.lower(BloodRequest.hospital_name).like(needle),
                func.lower(BloodRequest.city).like(needle),
            )
        )
    if status in REQUEST_STATUSES:
        query = query.filter(BloodRequest.status == status)
    if urgency in URGENCY_LEVELS:
        query = query.filter(BloodRequest.urgency_level == urgency)

    pagination = query.order_by(BloodRequest.created_at.desc()).paginate(
        page=page, per_page=15, error_out=False
    )
    return render_template(
        "admin/requests.html",
        pagination=pagination,
        requests_list=pagination.items,
        filters={"q": q, "status": status, "urgency": urgency},
        statuses=REQUEST_STATUSES,
        urgencies=URGENCY_LEVELS,
    )


@admin_bp.route("/requests/<int:request_id>/moderate", methods=["POST"])
@admin_required
def moderate_request(request_id: int):
    blood_req = db.session.get(BloodRequest, request_id)
    if blood_req is None:
        abort(404)
    action = (request.form.get("action") or "").strip()
    reason = (request.form.get("reason") or "").strip()[:300]

    if action == "hide":
        blood_req.moderated_hidden = True
        log_audit_event(
            action="request.hidden",
            entity_type="blood_request",
            entity_id=blood_req.id,
            summary=f"Hidden blood request {blood_req.reference_code} from public listings",
            actor_id=current_user.id,
            details={"reason": reason},
        )
        db.session.commit()
        flash(f"Request {blood_req.reference_code} hidden from public listings.", "info")
    elif action == "unhide":
        blood_req.moderated_hidden = False
        log_audit_event(
            action="request.unhidden",
            entity_type="blood_request",
            entity_id=blood_req.id,
            summary=f"Restored visibility of {blood_req.reference_code}",
            actor_id=current_user.id,
        )
        db.session.commit()
        flash(f"Request {blood_req.reference_code} restored to public listings.", "success")
    elif action == "cancel":
        if not reason:
            flash("A reason is required to administratively cancel a request.", "danger")
            return redirect(url_for("admin.requests_list"))
        try:
            transition_request_status(blood_req, REQUEST_CANCELLED, reason=reason)
            create_notification(
                recipient_id=blood_req.requester_id,
                title=f"Request {blood_req.reference_code} cancelled by admin",
                message=f"Administrator cancelled {blood_req.reference_code}. Reason: {reason}",
                notification_type=NOTIF_ADMIN_ACTION,
                entity_type="blood_request",
                entity_id=blood_req.id,
                entity_ref=blood_req.reference_code,
            )
            log_audit_event(
                action="request.admin_cancelled",
                entity_type="blood_request",
                entity_id=blood_req.id,
                summary=f"Administratively cancelled {blood_req.reference_code}",
                actor_id=current_user.id,
                details={"reason": reason},
            )
            db.session.commit()
            flash(f"Request {blood_req.reference_code} cancelled.", "success")
        except ValueError as exc:
            flash(str(exc), "warning")
    else:
        flash("Unknown moderation action.", "danger")

    return redirect(url_for("admin.requests_list"))


@admin_bp.route("/donations")
@admin_required
def donations_list():
    status = (request.args.get("status") or "").strip().lower()
    donor_q = (request.args.get("q") or "").strip()
    date_from = _parse_iso_date(request.args.get("date_from"))
    date_to = _parse_iso_date(request.args.get("date_to"))
    page = request.args.get("page", 1, type=int) or 1

    query = (
        DonationRecord.query.join(DonorProfile, DonationRecord.donor_id == DonorProfile.id)
        .join(User, DonorProfile.user_id == User.id)
        .options(
            joinedload(DonationRecord.donor).joinedload(DonorProfile.user),
            joinedload(DonationRecord.blood_request),
        )
    )
    if status in DONATION_STATUSES:
        query = query.filter(DonationRecord.status == status)
    if donor_q:
        needle = f"%{donor_q.lower()}%"
        query = query.filter(
            or_(
                func.lower(User.full_name).like(needle),
                func.lower(DonationRecord.hospital_name).like(needle),
            )
        )
    if date_from:
        query = query.filter(DonationRecord.donation_date >= date_from)
    if date_to:
        query = query.filter(DonationRecord.donation_date <= date_to)

    pagination = query.order_by(DonationRecord.donation_date.desc(), DonationRecord.id.desc()).paginate(
        page=page, per_page=15, error_out=False
    )
    return render_template(
        "admin/donations.html",
        pagination=pagination,
        donations=pagination.items,
        statuses=DONATION_STATUSES,
        filters={
            "status": status,
            "q": donor_q,
            "date_from": request.args.get("date_from", ""),
            "date_to": request.args.get("date_to", ""),
        },
    )


@admin_bp.route("/donations/<int:donation_id>/correct", methods=["POST"])
@admin_required
def correct_donation(donation_id: int):
    record = db.session.get(DonationRecord, donation_id)
    if record is None:
        abort(404)
    new_status = (request.form.get("status") or "").strip().lower()
    new_date = _parse_iso_date(request.form.get("donation_date")) or record.donation_date
    hospital = (request.form.get("hospital_name") or record.hospital_name).strip()
    notes = (request.form.get("notes") or "").strip()
    try:
        admin_correct_donation(
            record,
            new_status=new_status,
            donation_date=new_date,
            hospital_name=hospital,
            notes=notes,
            admin_user=current_user,
        )
        flash(f"Donation record #{record.id} updated and logged in audit history.", "success")
    except ValueError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("admin.donations_list"))


@admin_bp.route("/reports")
@admin_required
def reports_list():
    status = (request.args.get("status") or "").strip().lower()
    page = request.args.get("page", 1, type=int) or 1
    query = Report.query.options(
        joinedload(Report.reporter),
        joinedload(Report.target_user),
        joinedload(Report.target_request),
        joinedload(Report.resolved_by),
    )
    if status in REPORT_STATUSES:
        query = query.filter_by(status=status)
    pagination = query.order_by(Report.created_at.desc()).paginate(page=page, per_page=15, error_out=False)
    return render_template(
        "admin/reports.html",
        pagination=pagination,
        reports=pagination.items,
        status_filter=status,
        statuses=REPORT_STATUSES,
    )


@admin_bp.route("/reports/<int:report_id>/resolve", methods=["POST"])
@admin_required
def resolve_report(report_id: int):
    rep = db.session.get(Report, report_id)
    if rep is None:
        abort(404)
    new_status = (request.form.get("status") or "").strip().lower()
    notes = (request.form.get("resolution_notes") or "").strip()[:800]
    if new_status not in REPORT_STATUSES:
        flash("Invalid report status.", "danger")
        return redirect(url_for("admin.reports_list"))

    old_status = rep.status
    rep.status = new_status
    rep.resolution_notes = notes or None
    if new_status in ("resolved", "dismissed"):
        rep.resolved_by_id = current_user.id
        rep.resolved_at = utc_now()
    log_audit_event(
        action="report.updated",
        entity_type="report",
        entity_id=rep.id,
        summary=f"Report #{rep.id} status {old_status} -> {new_status}",
        actor_id=current_user.id,
        details={"notes": notes},
    )
    db.session.commit()
    flash(f"Report #{rep.id} updated to {rep.status_label}.", "success")
    return redirect(url_for("admin.reports_list"))


@admin_bp.route("/analytics")
@admin_required
def analytics():
    start_date = _parse_iso_date(request.args.get("start_date"))
    end_date = _parse_iso_date(request.args.get("end_date"))
    months = request.args.get("months", 6, type=int) or 6
    if months not in (3, 6, 12):
        months = 6

    payload = get_analytics_payload(start_date=start_date, end_date=end_date, months=months)
    overview = get_admin_overview_stats()
    return render_template(
        "admin/analytics.html",
        analytics=payload,
        overview=overview,
        filters={
            "start_date": request.args.get("start_date", ""),
            "end_date": request.args.get("end_date", ""),
            "months": months,
        },
    )


@admin_bp.route("/analytics/export.csv")
@admin_required
def export_analytics_csv():
    report_type = (request.args.get("report") or "blood_groups").strip()
    if report_type not in ("blood_groups", "requests_summary", "donations_monthly", "donors_by_city"):
        report_type = "blood_groups"
    start_date = _parse_iso_date(request.args.get("start_date"))
    end_date = _parse_iso_date(request.args.get("end_date"))

    filename, csv_content = build_analytics_csv(
        report_type, start_date=start_date, end_date=end_date
    )
    log_audit_event(
        action="analytics.export_csv",
        entity_type="report_export",
        summary=f"Exported aggregate CSV report '{report_type}'",
        actor_id=current_user.id,
        commit=True,
    )
    return Response(
        csv_content,
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@admin_bp.route("/audit-logs")
@admin_required
def audit_logs():
    action_q = (request.args.get("action") or "").strip()
    entity_type = (request.args.get("entity_type") or "").strip()
    page = request.args.get("page", 1, type=int) or 1

    query = AuditLog.query.options(joinedload(AuditLog.actor))
    if action_q:
        query = query.filter(func.lower(AuditLog.action).contains(action_q.lower()))
    if entity_type:
        query = query.filter(AuditLog.entity_type == entity_type)

    pagination = query.order_by(AuditLog.created_at.desc()).paginate(
        page=page, per_page=25, error_out=False
    )
    entity_types = sorted(
        {row[0] for row in db.session.query(AuditLog.entity_type).distinct().all() if row[0]}
    )
    return render_template(
        "admin/audit_logs.html",
        pagination=pagination,
        logs=pagination.items,
        entity_types=entity_types,
        filters={"action": action_q, "entity_type": entity_type},
    )


@admin_bp.route("/settings", methods=["GET", "POST"])
@admin_required
def settings():
    if request.method == "POST":
        full_name = (request.form.get("full_name") or "").strip()
        phone = (request.form.get("phone") or "").strip()
        if len(full_name) < 2 or len(full_name) > 120:
            flash("Full name must be between 2 and 120 characters.", "danger")
        elif not is_valid_phone(phone):
            flash("Enter a valid phone number (10–15 digits).", "danger")
        else:
            current_user.full_name = full_name
            current_user.phone = phone
            log_audit_event(
                action="admin.profile_updated",
                entity_type="user",
                entity_id=current_user.id,
                summary=f"Administrator #{current_user.id} updated profile info",
                actor_id=current_user.id,
            )
            db.session.commit()
            flash("Administrator profile updated.", "success")
        return redirect(url_for("admin.settings"))

    policies = {
        "availability_stale_days": current_app.config.get("AVAILABILITY_STALE_DAYS"),
        "default_request_expiry_days": current_app.config.get("DEFAULT_REQUEST_EXPIRY_DAYS"),
        "max_emergency_expiry_days": current_app.config.get("MAX_EMERGENCY_EXPIRY_DAYS"),
        "max_match_notifications": current_app.config.get("MAX_MATCH_NOTIFICATIONS"),
        "login_rate_limit_max": current_app.config.get("LOGIN_RATE_LIMIT_MAX"),
        "login_rate_limit_window_seconds": current_app.config.get("LOGIN_RATE_LIMIT_WINDOW_SECONDS"),
        "request_rate_limit_max": current_app.config.get("REQUEST_RATE_LIMIT_MAX"),
        "session_cookie_secure": current_app.config.get("SESSION_COOKIE_SECURE"),
        "database_backend": "PostgreSQL" if "postgres" in current_app.config.get("SQLALCHEMY_DATABASE_URI", "") else "SQLite",
    }
    return render_template("admin/settings.html", policies=policies)
