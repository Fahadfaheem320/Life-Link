"""Public blood requests listing, privacy-safe detail view, and abuse reporting routes."""

from __future__ import annotations

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user
from flask_wtf import FlaskForm
from wtforms import SelectField, SubmitField, TextAreaField
from wtforms.validators import DataRequired, Length

from app.extensions import db
from app.models.blood_request import BloodRequest, DonorResponse
from app.models.report import Report
from app.models.user import User
from app.services.notification_service import create_notification
from app.services.request_service import get_public_requests
from app.services.search_service import get_city_options
from app.utils.constants import (
    ACCOUNT_ACTIVE,
    NOTIF_ADMIN_ACTION,
    REPORT_CATEGORIES,
    REPORT_CATEGORY_LABELS,
    REPORT_PENDING,
    ROLE_ADMIN,
    URGENCY_LABELS,
    URGENCY_LEVELS,
)
from app.utils.decorators import active_account_required
from app.utils.security import is_rate_limited, record_rate_limit_hit

requests_bp = Blueprint("requests", __name__)


class ReportForm(FlaskForm):
    category = SelectField(
        "Reason for Report",
        choices=[(c, REPORT_CATEGORY_LABELS[c]) for c in REPORT_CATEGORIES],
        validators=[DataRequired()],
    )
    description = TextAreaField(
        "Details",
        validators=[
            DataRequired("Please describe why you are reporting this."),
            Length(min=15, max=1000, message="Please provide at least 15 characters of context."),
        ],
    )
    submit = SubmitField("Submit Report")


@requests_bp.route("/requests")
def index():
    """Public directory of active, non-expired, privacy-safe blood requests."""
    blood_group = (request.args.get("blood_group") or "").strip().upper()
    province = (request.args.get("province") or "").strip()
    city = (request.args.get("city") or "").strip()
    urgency = (request.args.get("urgency") or "").strip().lower()
    page = request.args.get("page", 1, type=int) or 1
    per_page = int(current_app.config.get("ITEMS_PER_PAGE", 12))

    pagination = get_public_requests(
        blood_group=blood_group,
        province=province,
        city=city,
        urgency=urgency,
        page=page,
        per_page=per_page,
    )
    filters = {
        "blood_group": blood_group,
        "province": province,
        "city": city,
        "urgency": urgency,
    }
    return render_template(
        "requests/index.html",
        pagination=pagination,
        requests_list=pagination.items,
        cities=get_city_options(province if province else None),
        filters=filters,
        urgency_levels=URGENCY_LEVELS,
        urgency_labels=URGENCY_LABELS,
        has_filters=any(filters.values()),
    )


@requests_bp.route("/requests/<int:request_id>")
def detail(request_id: int):
    """Privacy-safe detail view of a blood request with role-aware access checks."""
    blood_req = db.session.get(BloodRequest, request_id)
    if blood_req is None:
        abort(404)

    is_owner = current_user.is_authenticated and current_user.id == blood_req.requester_id
    is_admin = current_user.is_authenticated and current_user.role == ROLE_ADMIN
    is_invited = False
    if current_user.is_authenticated and current_user.donor_profile:
        is_invited = (
            DonorResponse.query.filter_by(
                blood_request_id=blood_req.id, donor_id=current_user.donor_profile.id
            ).first()
            is not None
        )

    if not (is_owner or is_admin or is_invited):
        if (
            not blood_req.is_public
            or blood_req.moderated_hidden
            or (blood_req.requester and blood_req.requester.account_status != ACCOUNT_ACTIVE)
        ):
            abort(404)

    if is_owner:
        return redirect(url_for("requester.request_detail", request_id=blood_req.id))
    if current_user.is_authenticated and current_user.is_donor:
        return redirect(url_for("donor.request_detail", request_id=blood_req.id))

    accepted_count = (
        DonorResponse.query.filter_by(blood_request_id=blood_req.id, status="accepted").count()
    )
    return render_template(
        "requests/detail.html",
        blood_request=blood_req,
        accepted_count=accepted_count,
    )


@requests_bp.route("/requests/<int:request_id>/report", methods=["GET", "POST"])
@active_account_required
def report_request(request_id: int):
    """Allow authenticated users to report a suspicious or misleading blood request."""
    blood_req = db.session.get(BloodRequest, request_id)
    if blood_req is None:
        abort(404)

    form = ReportForm()
    if form.validate_on_submit():
        key = f"user:{current_user.id}"
        if is_rate_limited("report", key, 10, 3600):
            abort(429)
        record_rate_limit_hit("report", key)

        report = Report(
            reporter_id=current_user.id,
            category=form.category.data,
            target_request_id=blood_req.id,
            target_user_id=blood_req.requester_id,
            description=form.description.data.strip(),
            status=REPORT_PENDING,
        )
        db.session.add(report)
        db.session.flush()
        for admin in User.query.filter_by(role=ROLE_ADMIN, account_status=ACCOUNT_ACTIVE).all():
            create_notification(
                recipient_id=admin.id,
                title=f"New report on {blood_req.reference_code}",
                message=f"A {report.category_label} report was submitted for review.",
                notification_type=NOTIF_ADMIN_ACTION,
                entity_type="report",
                entity_id=report.id,
            )
        db.session.commit()
        flash("Thank you. Your report has been submitted for administrator review.", "success")
        return redirect(url_for("requests.index"))

    return render_template(
        "requests/report.html",
        form=form,
        target_label=f"Blood Request {blood_req.reference_code}",
        target_subtitle=f"{blood_req.blood_group} • {blood_req.hospital_name}, {blood_req.city}",
    )


@requests_bp.route("/users/<int:user_id>/report", methods=["GET", "POST"])
@active_account_required
def report_user(user_id: int):
    """Allow authenticated users to report a suspicious account."""
    target = db.session.get(User, user_id)
    if target is None or target.id == current_user.id:
        abort(404)

    form = ReportForm()
    if form.validate_on_submit():
        key = f"user:{current_user.id}"
        if is_rate_limited("report", key, 10, 3600):
            abort(429)
        record_rate_limit_hit("report", key)

        report = Report(
            reporter_id=current_user.id,
            category=form.category.data,
            target_user_id=target.id,
            description=form.description.data.strip(),
            status=REPORT_PENDING,
        )
        db.session.add(report)
        db.session.flush()
        for admin in User.query.filter_by(role=ROLE_ADMIN, account_status=ACCOUNT_ACTIVE).all():
            create_notification(
                recipient_id=admin.id,
                title=f"New account report (#{target.id})",
                message=f"A {report.category_label} report was submitted for review.",
                notification_type=NOTIF_ADMIN_ACTION,
                entity_type="report",
                entity_id=report.id,
            )
        db.session.commit()
        flash("Thank you. Your report has been submitted for administrator review.", "success")
        return redirect(url_for("search.donors"))

    return render_template(
        "requests/report.html",
        form=form,
        target_label=f"Account: {target.full_name}",
        target_subtitle=target.role_label,
    )
