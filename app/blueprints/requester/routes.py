"""Requester dashboard, blood request creation/tracking, responses, and settings routes."""

from __future__ import annotations

from datetime import date

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, logout_user
from sqlalchemy import func
from sqlalchemy.orm import joinedload

from app.blueprints.requester.forms import (
    BloodRequestForm,
    RequesterAccountActionForm,
    RequesterProfileForm,
    ScheduleDonationForm,
)
from app.extensions import db
from app.models.blood_request import BloodRequest, DonorResponse
from app.models.donation import DonationRecord
from app.models.donor import DonorProfile
from app.services.donation_service import cancel_donation, confirm_donation, schedule_donation
from app.services.request_service import (
    calculate_expires_at,
    create_blood_request,
    find_duplicate_active_request,
    transition_request_status,
)
from app.utils.constants import (
    ACCOUNT_ACTIVE,
    ACCOUNT_DEACTIVATED,
    ACCOUNT_DELETION_REQUESTED,
    ACTIVE_REQUEST_STATUSES,
    REQUEST_CANCELLED,
    REQUEST_FULFILLED,
    REQUEST_STATUS_LABELS,
    REQUEST_STATUSES,
    RESPONSE_ACCEPTED,
    VISIBILITY_HIDDEN,
)
from app.utils.decorators import requester_required
from app.utils.security import is_rate_limited, log_audit_event, record_rate_limit_hit, utc_now
from app.utils.validators import normalize_city

requester_bp = Blueprint("requester", __name__)


def _get_owned_request_or_404(request_id: int) -> BloodRequest:
    req = db.session.get(BloodRequest, request_id)
    if req is None or req.requester_id != current_user.id:
        abort(404)
    return req


@requester_bp.route("/dashboard")
@requester_required
def dashboard():
    now = utc_now()
    total_requests = BloodRequest.query.filter_by(requester_id=current_user.id).count()
    active_requests = BloodRequest.query.filter(
        BloodRequest.requester_id == current_user.id,
        BloodRequest.status.in_(ACTIVE_REQUEST_STATUSES),
        BloodRequest.expires_at > now,
    ).count()
    accepted_responses = (
        db.session.query(func.count(DonorResponse.id))
        .join(BloodRequest, DonorResponse.blood_request_id == BloodRequest.id)
        .filter(
            BloodRequest.requester_id == current_user.id,
            DonorResponse.status == RESPONSE_ACCEPTED,
        )
        .scalar()
        or 0
    )
    fulfilled_requests = BloodRequest.query.filter_by(
        requester_id=current_user.id, status=REQUEST_FULFILLED
    ).count()

    recent_requests = (
        BloodRequest.query.filter_by(requester_id=current_user.id)
        .order_by(BloodRequest.created_at.desc())
        .limit(6)
        .all()
    )
    recent_responses = (
        DonorResponse.query.join(BloodRequest, DonorResponse.blood_request_id == BloodRequest.id)
        .options(joinedload(DonorResponse.blood_request), joinedload(DonorResponse.donor).joinedload(DonorProfile.user))
        .filter(BloodRequest.requester_id == current_user.id)
        .order_by(DonorResponse.updated_at.desc())
        .limit(5)
        .all()
    )
    return render_template(
        "requester/dashboard.html",
        stats={
            "total_requests": total_requests,
            "active_requests": active_requests,
            "accepted_responses": int(accepted_responses),
            "fulfilled_requests": fulfilled_requests,
        },
        recent_requests=recent_requests,
        recent_responses=recent_responses,
    )


@requester_bp.route("/requests/new", methods=["GET", "POST"])
@requester_required
def new_request():
    target_donor_id = request.args.get("donor_id", type=int) or request.form.get("target_donor_id", type=int)
    target_donor = None
    if target_donor_id:
        candidate = db.session.get(DonorProfile, target_donor_id)
        if (
            candidate
            and candidate.user
            and candidate.user.account_status == ACCOUNT_ACTIVE
            and candidate.profile_visibility != VISIBILITY_HIDDEN
            and candidate.user_id != current_user.id
        ):
            target_donor = candidate

    form = BloodRequestForm()
    if request.method == "GET" and target_donor:
        form.blood_group.data = target_donor.blood_group
        form.province.data = target_donor.province
        form.city.data = target_donor.city

    if form.validate_on_submit():
        rate_key = f"req:{current_user.id}"
        max_reqs = int(current_app.config.get("REQUEST_RATE_LIMIT_MAX", 10))
        window = int(current_app.config.get("REQUEST_RATE_LIMIT_WINDOW_SECONDS", 3600))
        if is_rate_limited("blood_request", rate_key, max_reqs, window):
            abort(429)

        dup = find_duplicate_active_request(
            requester_id=current_user.id,
            blood_group=form.blood_group.data,
            hospital_name=form.hospital_name.data,
            required_date=form.required_date.data,
        )
        if dup:
            flash(
                f"You already have an active request ({dup.reference_code}) with the same blood group, hospital, and required date.",
                "warning",
            )
            return redirect(url_for("requester.request_detail", request_id=dup.id))

        record_rate_limit_hit("blood_request", rate_key)
        created, notified_count = create_blood_request(
            requester=current_user,
            patient_reference=form.patient_reference.data,
            blood_group=form.blood_group.data,
            units_required=form.units_required.data,
            hospital_name=form.hospital_name.data,
            province=form.province.data,
            city=form.city.data,
            required_date=form.required_date.data,
            urgency_level=form.urgency_level.data,
            additional_info=form.additional_info.data,
            is_public=bool(form.is_public.data),
            target_donor=target_donor,
        )
        flash(
            f"Blood request {created.reference_code} created successfully. {notified_count} matching donor(s) notified in-app.",
            "success",
        )
        return redirect(url_for("requester.request_detail", request_id=created.id))

    return render_template("requester/new_request.html", form=form, target_donor=target_donor)


@requester_bp.route("/requests")
@requester_required
def my_requests():
    status_filter = (request.args.get("status") or "").strip().lower()
    page = request.args.get("page", 1, type=int) or 1

    query = BloodRequest.query.filter_by(requester_id=current_user.id)
    if status_filter in REQUEST_STATUSES:
        query = query.filter_by(status=status_filter)
    pagination = query.order_by(BloodRequest.created_at.desc()).paginate(
        page=page, per_page=12, error_out=False
    )
    return render_template(
        "requester/my_requests.html",
        pagination=pagination,
        requests_list=pagination.items,
        status_filter=status_filter,
        status_labels=REQUEST_STATUS_LABELS,
    )


@requester_bp.route("/requests/<int:request_id>")
@requester_required
def request_detail(request_id: int):
    blood_req = _get_owned_request_or_404(request_id)
    responses = (
        DonorResponse.query.options(joinedload(DonorResponse.donor).joinedload(DonorProfile.user))
        .filter_by(blood_request_id=blood_req.id)
        .order_by(DonorResponse.updated_at.desc())
        .all()
    )
    donations_map = {
        d.donor_id: d
        for d in DonationRecord.query.filter_by(blood_request_id=blood_req.id).all()
    }
    schedule_form = ScheduleDonationForm()
    schedule_form.hospital_name.data = blood_req.hospital_name
    schedule_form.city.data = blood_req.city
    schedule_form.donation_date.data = max(date.today(), blood_req.required_date)
    return render_template(
        "requester/request_detail.html",
        blood_request=blood_req,
        responses=responses,
        donations_map=donations_map,
        schedule_form=schedule_form,
    )


@requester_bp.route("/requests/<int:request_id>/edit", methods=["GET", "POST"])
@requester_required
def edit_request(request_id: int):
    blood_req = _get_owned_request_or_404(request_id)
    if blood_req.status not in ACTIVE_REQUEST_STATUSES:
        flash("Only active requests can be edited.", "warning")
        return redirect(url_for("requester.request_detail", request_id=blood_req.id))

    form = BloodRequestForm()
    if request.method == "GET":
        form.patient_reference.data = blood_req.patient_reference
        form.blood_group.data = blood_req.blood_group
        form.units_required.data = blood_req.units_required
        form.hospital_name.data = blood_req.hospital_name
        form.province.data = blood_req.province
        form.city.data = blood_req.city
        form.urgency_level.data = blood_req.urgency_level
        form.required_date.data = blood_req.required_date
        form.additional_info.data = blood_req.additional_info or ""
        form.is_public.data = blood_req.is_public

    if form.validate_on_submit():
        blood_req.patient_reference = form.patient_reference.data.strip()
        blood_req.blood_group = form.blood_group.data.strip().upper()
        blood_req.units_required = int(form.units_required.data)
        blood_req.hospital_name = form.hospital_name.data.strip()
        blood_req.province = form.province.data.strip()
        blood_req.city = normalize_city(form.city.data)
        blood_req.urgency_level = form.urgency_level.data
        blood_req.required_date = form.required_date.data
        blood_req.additional_info = (form.additional_info.data or "").strip() or None
        blood_req.is_public = bool(form.is_public.data)
        blood_req.expires_at = calculate_expires_at(
            blood_req.required_date, blood_req.urgency_level
        )
        db.session.commit()
        flash(f"Request {blood_req.reference_code} updated.", "success")
        return redirect(url_for("requester.request_detail", request_id=blood_req.id))

    return render_template("requester/edit_request.html", form=form, blood_request=blood_req)


@requester_bp.route("/requests/<int:request_id>/cancel", methods=["POST"])
@requester_required
def cancel_request(request_id: int):
    blood_req = _get_owned_request_or_404(request_id)
    reason = (request.form.get("reason") or "").strip()
    try:
        transition_request_status(blood_req, REQUEST_CANCELLED, reason=reason or "Cancelled by requester")
        flash(f"Blood request {blood_req.reference_code} has been cancelled.", "info")
    except ValueError as exc:
        flash(str(exc), "warning")
    return redirect(url_for("requester.request_detail", request_id=blood_req.id))


@requester_bp.route("/requests/<int:request_id>/fulfill", methods=["POST"])
@requester_required
def fulfill_request(request_id: int):
    blood_req = _get_owned_request_or_404(request_id)
    try:
        transition_request_status(blood_req, REQUEST_FULFILLED)
        flash(f"Blood request {blood_req.reference_code} marked as fulfilled.", "success")
    except ValueError as exc:
        flash(str(exc), "warning")
    return redirect(url_for("requester.request_detail", request_id=blood_req.id))


@requester_bp.route("/requests/<int:request_id>/schedule-donation", methods=["POST"])
@requester_required
def schedule_donor_donation(request_id: int):
    blood_req = _get_owned_request_or_404(request_id)
    donor_id = request.form.get("donor_id", type=int)
    donor_profile = db.session.get(DonorProfile, donor_id) if donor_id else None
    if donor_profile is None:
        flash("Select a valid accepted donor.", "danger")
        return redirect(url_for("requester.request_detail", request_id=blood_req.id))

    form = ScheduleDonationForm()
    if not form.validate_on_submit():
        flash("Please check the donation scheduling fields.", "danger")
        return redirect(url_for("requester.request_detail", request_id=blood_req.id))

    try:
        schedule_donation(
            blood_request=blood_req,
            donor_profile=donor_profile,
            donation_date=form.donation_date.data,
            hospital_name=form.hospital_name.data,
            city=form.city.data or blood_req.city,
            notes=form.notes.data,
            actor=current_user,
        )
        flash(
            "Donation appointment scheduled. It will count toward completed donations only after both participants confirm completion.",
            "success",
        )
    except (PermissionError, ValueError) as exc:
        flash(str(exc), "warning")
    return redirect(url_for("requester.request_detail", request_id=blood_req.id))


@requester_bp.route("/donations/<int:donation_id>/confirm", methods=["POST"])
@requester_required
def confirm_requester_donation(donation_id: int):
    record = db.session.get(DonationRecord, donation_id)
    if record is None or not record.blood_request or record.blood_request.requester_id != current_user.id:
        abort(404)
    try:
        _, completed = confirm_donation(record, current_user)
        if completed:
            flash("Donation completion confirmed by both participants!", "success")
        else:
            flash("Your confirmation is recorded. Awaiting the donor's confirmation.", "info")
    except (PermissionError, ValueError) as exc:
        flash(str(exc), "warning")
    return redirect(url_for("requester.request_detail", request_id=record.blood_request_id))


@requester_bp.route("/donations/<int:donation_id>/cancel", methods=["POST"])
@requester_required
def cancel_requester_donation(donation_id: int):
    record = db.session.get(DonationRecord, donation_id)
    if record is None or not record.blood_request or record.blood_request.requester_id != current_user.id:
        abort(404)
    try:
        cancel_donation(record, current_user, reason=request.form.get("reason", ""))
        flash("Scheduled donation cancelled.", "info")
    except (PermissionError, ValueError) as exc:
        flash(str(exc), "warning")
    return redirect(url_for("requester.request_detail", request_id=record.blood_request_id))


@requester_bp.route("/responses")
@requester_required
def responses():
    status_filter = (request.args.get("status") or "").strip().lower()
    page = request.args.get("page", 1, type=int) or 1
    query = (
        DonorResponse.query.join(BloodRequest, DonorResponse.blood_request_id == BloodRequest.id)
        .options(
            joinedload(DonorResponse.blood_request),
            joinedload(DonorResponse.donor).joinedload(DonorProfile.user),
        )
        .filter(BloodRequest.requester_id == current_user.id)
    )
    if status_filter in ("pending", "accepted", "declined", "withdrawn"):
        query = query.filter(DonorResponse.status == status_filter)
    pagination = query.order_by(DonorResponse.updated_at.desc()).paginate(
        page=page, per_page=15, error_out=False
    )
    return render_template(
        "requester/responses.html",
        pagination=pagination,
        responses=pagination.items,
        status_filter=status_filter,
    )


@requester_bp.route("/notifications")
@requester_required
def notifications():
    return redirect(url_for("notifications.index"))


@requester_bp.route("/settings", methods=["GET", "POST"])
@requester_required
def settings():
    profile_form = RequesterProfileForm(prefix="profile")
    deactivate_form = RequesterAccountActionForm(prefix="deactivate")
    delete_form = RequesterAccountActionForm(prefix="delete")

    if request.method == "GET":
        profile_form.full_name.data = current_user.full_name
        profile_form.phone.data = current_user.phone

    if request.method == "POST":
        form_name = request.form.get("form_name", "")
        if form_name == "profile" and profile_form.validate_on_submit():
            current_user.full_name = profile_form.full_name.data.strip()
            current_user.phone = profile_form.phone.data.strip()
            db.session.commit()
            flash("Contact details updated.", "success")
            return redirect(url_for("requester.settings"))

        if form_name == "deactivate" and deactivate_form.validate_on_submit():
            if not current_user.check_password(deactivate_form.current_password.data):
                flash("Password confirmation failed.", "danger")
                return redirect(url_for("requester.settings"))
            current_user.account_status = ACCOUNT_DEACTIVATED
            current_user.deactivation_reason = (deactivate_form.reason.data or "").strip() or "Owner deactivated account"
            log_audit_event(
                action="account.deactivated",
                entity_type="user",
                entity_id=current_user.id,
                summary=f"Requester account #{current_user.id} deactivated by owner",
                actor_id=current_user.id,
            )
            db.session.commit()
            logout_user()
            flash("Your account has been deactivated.", "info")
            return redirect(url_for("main.index"))

        if form_name == "delete" and delete_form.validate_on_submit():
            if not current_user.check_password(delete_form.current_password.data):
                flash("Password confirmation failed.", "danger")
                return redirect(url_for("requester.settings"))
            current_user.account_status = ACCOUNT_DELETION_REQUESTED
            current_user.deletion_requested_at = utc_now()
            current_user.deactivation_reason = (delete_form.reason.data or "").strip() or "Owner requested deletion"
            log_audit_event(
                action="account.deletion_requested",
                entity_type="user",
                entity_id=current_user.id,
                summary=f"Requester account #{current_user.id} requested deletion",
                actor_id=current_user.id,
            )
            db.session.commit()
            logout_user()
            flash("Your account deletion request has been logged for administrator review.", "info")
            return redirect(url_for("main.index"))

    return render_template(
        "requester/settings.html",
        profile_form=profile_form,
        deactivate_form=deactivate_form,
        delete_form=delete_form,
    )
