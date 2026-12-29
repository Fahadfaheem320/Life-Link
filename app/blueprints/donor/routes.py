"""Donor dashboard, profile, availability, incoming requests, donations, and settings routes."""

from __future__ import annotations

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, logout_user
from sqlalchemy import case, func
from sqlalchemy.orm import joinedload

from app.blueprints.donor.forms import (
    AccountActionForm,
    DonorPrivacyForm,
    DonorProfileForm,
    DonorResponseForm,
)
from app.extensions import db
from app.models.blood_request import BloodRequest, DonorResponse
from app.models.donation import DonationRecord
from app.models.donor import DonorProfile
from app.services.donation_service import (
    cancel_donation,
    confirm_donation,
    get_donor_monthly_activity,
)
from app.services.donor_service import (
    set_availability,
    update_donor_profile,
    update_privacy_settings,
)
from app.services.notification_service import get_recent_notifications
from app.services.request_service import can_donor_access_request, respond_to_request
from app.utils.constants import (
    ACCOUNT_ACTIVE,
    ACCOUNT_DEACTIVATED,
    ACCOUNT_DELETION_REQUESTED,
    ACTIVE_REQUEST_STATUSES,
    AVAILABILITY_AVAILABLE,
    AVAILABILITY_UNAVAILABLE,
    DONATION_CANCELLED,
    DONATION_COMPLETED,
    DONATION_SCHEDULED,
    RESPONSE_ACCEPTED,
    RESPONSE_PENDING,
    URGENCY_EMERGENCY,
    URGENCY_URGENT,
    VISIBILITY_PUBLIC,
)
from app.utils.decorators import donor_required
from app.utils.security import log_audit_event, utc_now

donor_bp = Blueprint("donor", __name__)


def _get_or_abort_profile() -> DonorProfile:
    profile = current_user.donor_profile
    if profile is None:
        # Ensure donor account always has a profile object if somehow missing
        profile = DonorProfile(
            user_id=current_user.id,
            blood_group="O+",
            province="Khyber Pakhtunkhwa",
            city="Peshawar",
            availability_status=AVAILABILITY_UNAVAILABLE,
            availability_updated_at=utc_now(),
            profile_visibility=VISIBILITY_PUBLIC,
        )
        db.session.add(profile)
        db.session.commit()
    return profile


@donor_bp.route("/dashboard")
@donor_required
def dashboard():
    profile = _get_or_abort_profile()
    now = utc_now()
    stale_days = int(current_app.config.get("AVAILABILITY_STALE_DAYS", 30))

    pending_direct = (
        db.session.query(func.count(DonorResponse.id))
        .join(BloodRequest, DonorResponse.blood_request_id == BloodRequest.id)
        .filter(
            DonorResponse.donor_id == profile.id,
            DonorResponse.status == RESPONSE_PENDING,
            BloodRequest.status.in_(ACTIVE_REQUEST_STATUSES),
            BloodRequest.expires_at > now,
        )
        .scalar()
        or 0
    )
    accepted_count = (
        db.session.query(func.count(DonorResponse.id))
        .filter(DonorResponse.donor_id == profile.id, DonorResponse.status == RESPONSE_ACCEPTED)
        .scalar()
        or 0
    )
    # Matching active public requests for quick preview
    urgency_rank = case(
        (BloodRequest.urgency_level == URGENCY_EMERGENCY, 0),
        (BloodRequest.urgency_level == URGENCY_URGENT, 1),
        else_=2,
    )
    recent_requests = (
        BloodRequest.query.join(
            DonorResponse,
            (DonorResponse.blood_request_id == BloodRequest.id)
            & (DonorResponse.donor_id == profile.id),
            isouter=True,
        )
        .filter(
            BloodRequest.status.in_(ACTIVE_REQUEST_STATUSES),
            BloodRequest.expires_at > now,
            BloodRequest.requester_id != current_user.id,
            (
                (BloodRequest.is_public.is_(True) & BloodRequest.moderated_hidden.is_(False))
                | (DonorResponse.donor_id == profile.id)
            ),
        )
        .order_by(urgency_rank, BloodRequest.required_date.asc(), BloodRequest.created_at.desc())
        .limit(5)
        .all()
    )
    response_map = {
        r.blood_request_id: r
        for r in DonorResponse.query.filter_by(donor_id=profile.id).all()
    }
    recent_donations = (
        DonationRecord.query.filter_by(donor_id=profile.id)
        .order_by(DonationRecord.donation_date.desc(), DonationRecord.id.desc())
        .limit(5)
        .all()
    )
    monthly_activity = get_donor_monthly_activity(profile.id, months=6)
    recent_notifications = get_recent_notifications(current_user.id, limit=5)

    return render_template(
        "donor/dashboard.html",
        profile=profile,
        stats={
            "confirmed_donations": profile.total_confirmed_donations,
            "pending_requests": int(pending_direct),
            "accepted_requests": int(accepted_count),
            "availability": profile.availability_status,
        },
        recent_requests=recent_requests,
        response_map=response_map,
        recent_donations=recent_donations,
        monthly_activity=monthly_activity,
        recent_notifications=recent_notifications,
        completion=profile.completion_percentage,
        is_stale=profile.is_availability_stale(stale_days),
        stale_days=stale_days,
    )


@donor_bp.route("/profile")
@donor_required
def profile():
    donor = _get_or_abort_profile()
    stale_days = int(current_app.config.get("AVAILABILITY_STALE_DAYS", 30))
    return render_template(
        "donor/profile.html",
        profile=donor,
        completion=donor.completion_percentage,
        is_stale=donor.is_availability_stale(stale_days),
        stale_days=stale_days,
    )


@donor_bp.route("/profile/edit", methods=["GET", "POST"])
@donor_required
def edit_profile():
    donor = _get_or_abort_profile()
    form = DonorProfileForm()
    if request.method == "GET":
        form.full_name.data = current_user.full_name
        form.phone.data = current_user.phone
        form.blood_group.data = donor.blood_group
        form.province.data = donor.province
        form.city.data = donor.city
        form.general_area.data = donor.general_area or ""
        form.availability_status.data = donor.availability_status
        form.bio.data = donor.bio or ""
        form.profile_visibility.data = donor.profile_visibility
        form.contact_sharing_consent.data = donor.contact_sharing_consent
        form.show_donation_count.data = donor.show_donation_count

    if form.validate_on_submit():
        update_donor_profile(
            donor,
            full_name=form.full_name.data,
            phone=form.phone.data,
            blood_group=form.blood_group.data,
            province=form.province.data,
            city=form.city.data,
            general_area=form.general_area.data,
            bio=form.bio.data,
            availability_status=form.availability_status.data,
            profile_visibility=form.profile_visibility.data,
            contact_sharing_consent=form.contact_sharing_consent.data,
            show_donation_count=form.show_donation_count.data,
        )
        flash("Your donor profile has been updated.", "success")
        return redirect(url_for("donor.profile"))

    return render_template("donor/edit_profile.html", form=form, profile=donor)


@donor_bp.route("/availability", methods=["POST"])
@donor_required
def toggle_availability():
    donor = _get_or_abort_profile()
    requested = (request.form.get("status") or "").strip().lower()
    if requested not in (AVAILABILITY_AVAILABLE, AVAILABILITY_UNAVAILABLE):
        requested = (
            AVAILABILITY_UNAVAILABLE
            if donor.availability_status == AVAILABILITY_AVAILABLE
            else AVAILABILITY_AVAILABLE
        )
    set_availability(donor, requested)
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify(
            {
                "ok": True,
                "status": donor.availability_status,
                "updated_at": donor.availability_updated_at.strftime("%b %d, %Y %H:%M UTC"),
            }
        )
    label = "Available" if donor.availability_status == AVAILABILITY_AVAILABLE else "Unavailable"
    flash(f"Your availability status is now set to {label}.", "success")
    referrer = request.referrer
    if referrer and url_for("donor.profile") in referrer:
        return redirect(url_for("donor.profile"))
    return redirect(url_for("donor.dashboard"))


@donor_bp.route("/requests")
@donor_required
def incoming_requests():
    donor = _get_or_abort_profile()
    now = utc_now()
    scope = (request.args.get("scope") or "matching").strip()
    page = request.args.get("page", 1, type=int) or 1

    urgency_rank = case(
        (BloodRequest.urgency_level == URGENCY_EMERGENCY, 0),
        (BloodRequest.urgency_level == URGENCY_URGENT, 1),
        else_=2,
    )

    if scope == "responded":
        pagination = (
            DonorResponse.query.options(joinedload(DonorResponse.blood_request))
            .filter_by(donor_id=donor.id)
            .order_by(DonorResponse.updated_at.desc())
            .paginate(page=page, per_page=12, error_out=False)
        )
        return render_template(
            "donor/requests.html",
            scope=scope,
            pagination=pagination,
            responses=pagination.items,
            requests_list=[],
            response_map={},
            profile=donor,
        )

    base = BloodRequest.query.join(
        DonorResponse,
        (DonorResponse.blood_request_id == BloodRequest.id) & (DonorResponse.donor_id == donor.id),
        isouter=True,
    ).filter(
        BloodRequest.status.in_(ACTIVE_REQUEST_STATUSES),
        BloodRequest.expires_at > now,
        BloodRequest.requester_id != current_user.id,
        (
            (BloodRequest.is_public.is_(True) & BloodRequest.moderated_hidden.is_(False))
            | (DonorResponse.donor_id == donor.id)
        ),
    )

    if scope == "matching":
        base = base.filter(
            (BloodRequest.blood_group == donor.blood_group)
            | (DonorResponse.is_direct_request.is_(True))
        )

    pagination = base.order_by(
        urgency_rank, BloodRequest.required_date.asc(), BloodRequest.created_at.desc()
    ).paginate(page=page, per_page=12, error_out=False)
    response_map = {
        r.blood_request_id: r
        for r in DonorResponse.query.filter_by(donor_id=donor.id).all()
    }
    return render_template(
        "donor/requests.html",
        scope=scope,
        pagination=pagination,
        requests_list=pagination.items,
        responses=[],
        response_map=response_map,
        profile=donor,
    )


@donor_bp.route("/requests/<int:request_id>")
@donor_required
def request_detail(request_id: int):
    donor = _get_or_abort_profile()
    blood_req = db.session.get(BloodRequest, request_id)
    if blood_req is None or not can_donor_access_request(blood_req, donor):
        abort(404)

    existing_response = DonorResponse.query.filter_by(
        blood_request_id=blood_req.id, donor_id=donor.id
    ).first()
    existing_donation = DonationRecord.query.filter_by(
        blood_request_id=blood_req.id, donor_id=donor.id
    ).first()

    form = DonorResponseForm()
    form.contact_sharing_authorized.data = (
        existing_response.contact_sharing_authorized
        if existing_response
        else donor.contact_sharing_consent
    )
    return render_template(
        "donor/request_detail.html",
        blood_request=blood_req,
        existing_response=existing_response,
        existing_donation=existing_donation,
        profile=donor,
        form=form,
    )


@donor_bp.route("/requests/<int:request_id>/respond", methods=["POST"])
@donor_required
def respond(request_id: int):
    donor = _get_or_abort_profile()
    blood_req = db.session.get(BloodRequest, request_id)
    if blood_req is None:
        abort(404)

    form = DonorResponseForm()
    if not form.validate_on_submit():
        flash("Please check your response details and try again.", "danger")
        return redirect(url_for("donor.request_detail", request_id=request_id))

    try:
        resp = respond_to_request(
            blood_request=blood_req,
            donor_profile=donor,
            action=form.action.data,
            response_message=form.response_message.data or "",
            contact_sharing_authorized=bool(form.contact_sharing_authorized.data),
        )
        msg_map = {
            "accepted": "Thank you! You accepted this blood request. Remember that final medical screening happens at the hospital.",
            "declined": "You declined this blood request.",
            "withdrawn": "Your acceptance has been withdrawn.",
        }
        flash(msg_map.get(resp.status, "Response recorded."), "success")
    except PermissionError:
        abort(403)
    except ValueError as exc:
        flash(str(exc), "warning")

    return redirect(url_for("donor.request_detail", request_id=request_id))


@donor_bp.route("/donations")
@donor_required
def donations():
    donor = _get_or_abort_profile()
    status_filter = (request.args.get("status") or "").strip().lower()
    page = request.args.get("page", 1, type=int) or 1

    query = DonationRecord.query.options(joinedload(DonationRecord.blood_request)).filter_by(
        donor_id=donor.id
    )
    if status_filter in (DONATION_SCHEDULED, DONATION_COMPLETED, DONATION_CANCELLED):
        query = query.filter_by(status=status_filter)

    pagination = query.order_by(
        DonationRecord.donation_date.desc(), DonationRecord.id.desc()
    ).paginate(page=page, per_page=12, error_out=False)

    monthly_activity = get_donor_monthly_activity(donor.id, months=6)
    counts = {
        "completed": donor.total_confirmed_donations,
        "scheduled": DonationRecord.query.filter_by(
            donor_id=donor.id, status=DONATION_SCHEDULED
        ).count(),
        "cancelled": DonationRecord.query.filter_by(
            donor_id=donor.id, status=DONATION_CANCELLED
        ).count(),
    }
    return render_template(
        "donor/donations.html",
        profile=donor,
        pagination=pagination,
        donations=pagination.items,
        status_filter=status_filter,
        monthly_activity=monthly_activity,
        counts=counts,
    )


@donor_bp.route("/donations/<int:donation_id>/confirm", methods=["POST"])
@donor_required
def confirm_donor_donation(donation_id: int):
    donor = _get_or_abort_profile()
    record = db.session.get(DonationRecord, donation_id)
    if record is None or record.donor_id != donor.id:
        abort(404)
    try:
        _, completed = confirm_donation(record, current_user)
        if completed:
            flash("Donation completion confirmed! Your donation history has been updated.", "success")
        else:
            flash(
                "Your confirmation was recorded. This donation will be marked completed once the requester also confirms.",
                "info",
            )
    except (PermissionError, ValueError) as exc:
        flash(str(exc), "warning")
    return redirect(url_for("donor.donations"))


@donor_bp.route("/donations/<int:donation_id>/cancel", methods=["POST"])
@donor_required
def cancel_donor_donation(donation_id: int):
    donor = _get_or_abort_profile()
    record = db.session.get(DonationRecord, donation_id)
    if record is None or record.donor_id != donor.id:
        abort(404)
    try:
        cancel_donation(record, current_user, reason=request.form.get("reason", ""))
        flash("Scheduled donation cancelled.", "info")
    except (PermissionError, ValueError) as exc:
        flash(str(exc), "warning")
    return redirect(url_for("donor.donations"))


@donor_bp.route("/notifications")
@donor_required
def notifications():
    return redirect(url_for("notifications.index"))


@donor_bp.route("/settings", methods=["GET", "POST"])
@donor_required
def settings():
    donor = _get_or_abort_profile()
    privacy_form = DonorPrivacyForm(prefix="privacy")
    deactivate_form = AccountActionForm(prefix="deactivate")
    delete_form = AccountActionForm(prefix="delete")

    if request.method == "GET":
        privacy_form.profile_visibility.data = donor.profile_visibility
        privacy_form.contact_sharing_consent.data = donor.contact_sharing_consent
        privacy_form.show_donation_count.data = donor.show_donation_count

    if request.method == "POST":
        form_name = request.form.get("form_name", "")
        if form_name == "privacy" and privacy_form.validate_on_submit():
            update_privacy_settings(
                donor,
                profile_visibility=privacy_form.profile_visibility.data,
                contact_sharing_consent=bool(privacy_form.contact_sharing_consent.data),
                show_donation_count=bool(privacy_form.show_donation_count.data),
            )
            flash("Privacy preferences saved.", "success")
            return redirect(url_for("donor.settings"))

        if form_name == "deactivate" and deactivate_form.validate_on_submit():
            if not current_user.check_password(deactivate_form.current_password.data):
                flash("Password confirmation failed. Account was not deactivated.", "danger")
                return redirect(url_for("donor.settings"))
            current_user.account_status = ACCOUNT_DEACTIVATED
            current_user.deactivation_reason = (deactivate_form.reason.data or "").strip() or "User requested deactivation"
            donor.availability_status = AVAILABILITY_UNAVAILABLE
            log_audit_event(
                action="account.deactivated",
                entity_type="user",
                entity_id=current_user.id,
                summary=f"Donor account #{current_user.id} deactivated by owner",
                actor_id=current_user.id,
            )
            db.session.commit()
            logout_user()
            flash("Your account has been deactivated. Contact an administrator if you wish to restore it.", "info")
            return redirect(url_for("main.index"))

        if form_name == "delete" and delete_form.validate_on_submit():
            if not current_user.check_password(delete_form.current_password.data):
                flash("Password confirmation failed. Deletion request was not submitted.", "danger")
                return redirect(url_for("donor.settings"))
            current_user.account_status = ACCOUNT_DELETION_REQUESTED
            current_user.deletion_requested_at = utc_now()
            current_user.deactivation_reason = (delete_form.reason.data or "").strip() or "User requested account deletion"
            donor.availability_status = AVAILABILITY_UNAVAILABLE
            log_audit_event(
                action="account.deletion_requested",
                entity_type="user",
                entity_id=current_user.id,
                summary=f"Donor account #{current_user.id} requested deletion",
                actor_id=current_user.id,
            )
            db.session.commit()
            logout_user()
            flash("Your deletion request has been logged and your account is now hidden from search.", "info")
            return redirect(url_for("main.index"))

    return render_template(
        "donor/settings.html",
        profile=donor,
        privacy_form=privacy_form,
        deactivate_form=deactivate_form,
        delete_form=delete_form,
        is_active=(current_user.account_status == ACCOUNT_ACTIVE),
    )
