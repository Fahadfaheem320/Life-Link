"""Blood request lifecycle, donor response, matching notifications, and expiration service."""

from __future__ import annotations

import secrets
import string
from datetime import date, datetime, time, timedelta, timezone

from flask import current_app
from sqlalchemy import case, func
from sqlalchemy.orm import joinedload

from app.extensions import db
from app.models.blood_request import BloodRequest, DonorResponse
from app.models.donor import DonorProfile
from app.models.user import User
from app.services.notification_service import create_notification
from app.utils.constants import (
    ACCOUNT_ACTIVE,
    ACTIVE_REQUEST_STATUSES,
    AVAILABILITY_AVAILABLE,
    BLOOD_GROUPS,
    NOTIF_DIRECT_REQUEST,
    NOTIF_NEW_REQUEST,
    NOTIF_REQUEST_ACCEPTED,
    NOTIF_REQUEST_CANCELLED,
    NOTIF_REQUEST_DECLINED,
    NOTIF_REQUEST_EXPIRED,
    NOTIF_REQUEST_FULFILLED,
    NOTIF_REQUEST_WITHDRAWN,
    PROVINCES,
    REQUEST_CANCELLED,
    REQUEST_EXPIRED,
    REQUEST_FULFILLED,
    REQUEST_IN_PROGRESS,
    REQUEST_PENDING,
    RESPONSE_ACCEPTED,
    RESPONSE_DECLINED,
    RESPONSE_PENDING,
    RESPONSE_WITHDRAWN,
    ROLE_DONOR,
    URGENCY_EMERGENCY,
    URGENCY_LEVELS,
    URGENCY_URGENT,
    VALID_REQUEST_TRANSITIONS,
    VISIBILITY_HIDDEN,
)
from app.utils.security import utc_now
from app.utils.validators import normalize_city

_ALPHABET = string.ascii_uppercase + string.digits


def generate_reference_code() -> str:
    """Generate a unique human-readable request reference such as REQ-2026-A7K9Q2."""
    year = utc_now().year
    for _ in range(20):
        suffix = "".join(secrets.choice(_ALPHABET) for _ in range(6))
        code = f"REQ-{year}-{suffix}"
        if not db.session.query(BloodRequest.id).filter_by(reference_code=code).first():
            return code
    return f"REQ-{year}-{secrets.token_hex(4).upper()}"


def calculate_expires_at(required_date: date, urgency_level: str) -> datetime:
    """Compute UTC expiration timestamp bounded by urgency and required date."""
    now = utc_now()
    default_days = int(current_app.config.get("DEFAULT_REQUEST_EXPIRY_DAYS", 7))
    emergency_days = int(current_app.config.get("MAX_EMERGENCY_EXPIRY_DAYS", 3))

    end_of_required_day = datetime.combine(required_date, time(23, 59, 59), tzinfo=timezone.utc)
    if urgency_level == URGENCY_EMERGENCY:
        cap = now + timedelta(days=emergency_days)
        return max(now + timedelta(hours=12), min(end_of_required_day + timedelta(days=1), cap))
    return max(end_of_required_day, now + timedelta(days=default_days))


def find_duplicate_active_request(
    *, requester_id: int, blood_group: str, hospital_name: str, required_date: date
) -> BloodRequest | None:
    """Prevent duplicate active blood requests with the same key details."""
    now = utc_now()
    return (
        BloodRequest.query.filter(
            BloodRequest.requester_id == requester_id,
            BloodRequest.blood_group == blood_group.strip().upper(),
            func.lower(BloodRequest.hospital_name) == hospital_name.strip().lower(),
            BloodRequest.required_date == required_date,
            BloodRequest.status.in_(ACTIVE_REQUEST_STATUSES),
            BloodRequest.expires_at > now,
        )
        .first()
    )


def create_blood_request(
    *,
    requester: User,
    patient_reference: str,
    blood_group: str,
    units_required: int,
    hospital_name: str,
    province: str,
    city: str,
    required_date: date,
    urgency_level: str,
    additional_info: str | None = None,
    is_public: bool = True,
    target_donor: DonorProfile | None = None,
) -> tuple[BloodRequest, int]:
    """Create a blood request and notify direct or matching active available donors."""
    clean_group = blood_group.strip().upper()
    clean_city = normalize_city(city)
    clean_province = province.strip()
    clean_hospital = hospital_name.strip()

    req = BloodRequest(
        reference_code=generate_reference_code(),
        requester_id=requester.id,
        patient_reference=patient_reference.strip(),
        blood_group=clean_group,
        units_required=int(units_required),
        hospital_name=clean_hospital,
        province=clean_province,
        city=clean_city,
        urgency_level=urgency_level,
        required_date=required_date,
        additional_info=(additional_info or "").strip() or None,
        is_public=bool(is_public),
        status=REQUEST_PENDING,
        expires_at=calculate_expires_at(required_date, urgency_level),
    )
    db.session.add(req)
    db.session.flush()

    notified_user_ids: set[int] = {requester.id}
    notified_count = 0

    # Direct request invitation
    if target_donor and target_donor.user and target_donor.user.account_status == ACCOUNT_ACTIVE:
        if target_donor.user_id != requester.id:
            invitation = DonorResponse(
                blood_request_id=req.id,
                donor_id=target_donor.id,
                status=RESPONSE_PENDING,
                is_direct_request=True,
            )
            db.session.add(invitation)
            create_notification(
                recipient_id=target_donor.user_id,
                title=f"Direct {req.urgency_label} Request ({req.blood_group})",
                message=(
                    f"You received a direct blood request ({req.reference_code}) for "
                    f"{req.blood_group} at {req.hospital_name}, {req.city}."
                ),
                notification_type=NOTIF_DIRECT_REQUEST,
                entity_type="blood_request",
                entity_id=req.id,
                entity_ref=req.reference_code,
            )
            notified_user_ids.add(target_donor.user_id)
            notified_count += 1

    # Notify matching available donors for public requests (rate-capped)
    if req.is_public:
        max_notify = int(current_app.config.get("MAX_MATCH_NOTIFICATIONS", 50))
        matching_donors = (
            DonorProfile.query.join(User, DonorProfile.user_id == User.id)
            .filter(
                User.account_status == ACCOUNT_ACTIVE,
                User.role == ROLE_DONOR,
                DonorProfile.availability_status == AVAILABILITY_AVAILABLE,
                DonorProfile.profile_visibility != VISIBILITY_HIDDEN,
                DonorProfile.blood_group == clean_group,
                func.lower(DonorProfile.city) == clean_city.lower(),
                ~User.id.in_(notified_user_ids),
            )
            .order_by(DonorProfile.availability_updated_at.desc())
            .limit(max_notify)
            .all()
        )
        prefix = "EMERGENCY: " if req.urgency_level == URGENCY_EMERGENCY else ""
        for donor in matching_donors:
            create_notification(
                recipient_id=donor.user_id,
                title=f"{prefix}{req.blood_group} Blood Request in {req.city}",
                message=(
                    f"Request {req.reference_code} needs {req.units_required} unit(s) of "
                    f"{req.blood_group} at {req.hospital_name}, {req.city} by {req.required_date}."
                ),
                notification_type=NOTIF_NEW_REQUEST,
                entity_type="blood_request",
                entity_id=req.id,
                entity_ref=req.reference_code,
            )
            notified_count += 1

    db.session.commit()
    return req, notified_count


def can_donor_access_request(blood_request: BloodRequest, donor_profile: DonorProfile) -> bool:
    """Verify whether a donor is authorized to view a blood request."""
    if blood_request.is_public and not blood_request.moderated_hidden:
        return True
    invited = (
        db.session.query(DonorResponse.id)
        .filter_by(blood_request_id=blood_request.id, donor_id=donor_profile.id)
        .first()
    )
    return invited is not None


def respond_to_request(
    *,
    blood_request: BloodRequest,
    donor_profile: DonorProfile,
    action: str,
    response_message: str = "",
    contact_sharing_authorized: bool = False,
) -> DonorResponse:
    """Handle donor accept, decline, or withdraw actions with strict transition checks."""
    if blood_request.status not in ACTIVE_REQUEST_STATUSES or blood_request.is_expired_by_time:
        raise ValueError("This blood request is no longer active.")
    if blood_request.requester_id == donor_profile.user_id:
        raise ValueError("You cannot respond to your own blood request.")
    if not can_donor_access_request(blood_request, donor_profile):
        raise PermissionError("You are not authorized to respond to this private request.")

    response = DonorResponse.query.filter_by(
        blood_request_id=blood_request.id, donor_id=donor_profile.id
    ).first()
    now = utc_now()
    clean_msg = (response_message or "").strip()[:500] or None

    if action == "accept":
        if response and response.status == RESPONSE_ACCEPTED:
            # Allow updating consent/message idempotently
            response.response_message = clean_msg if clean_msg is not None else response.response_message
            response.contact_sharing_authorized = bool(contact_sharing_authorized)
            db.session.commit()
            return response
        if response is None:
            response = DonorResponse(
                blood_request_id=blood_request.id,
                donor_id=donor_profile.id,
            )
            db.session.add(response)
        response.status = RESPONSE_ACCEPTED
        response.response_message = clean_msg
        response.contact_sharing_authorized = bool(contact_sharing_authorized)
        response.responded_at = now
        if blood_request.status == REQUEST_PENDING:
            blood_request.status = REQUEST_IN_PROGRESS
        consent_note = (
            "They authorized sharing contact details with you."
            if response.contact_sharing_authorized
            else "Contact sharing was not authorized yet."
        )
        create_notification(
            recipient_id=blood_request.requester_id,
            title=f"Donor accepted {blood_request.reference_code}",
            message=f"A {donor_profile.blood_group} donor accepted your request ({blood_request.reference_code}). {consent_note}",
            notification_type=NOTIF_REQUEST_ACCEPTED,
            entity_type="blood_request",
            entity_id=blood_request.id,
            entity_ref=blood_request.reference_code,
        )

    elif action == "decline":
        if response and response.status == RESPONSE_ACCEPTED:
            raise ValueError("Withdraw your acceptance before declining.")
        if response is None:
            response = DonorResponse(
                blood_request_id=blood_request.id,
                donor_id=donor_profile.id,
            )
            db.session.add(response)
        response.status = RESPONSE_DECLINED
        response.response_message = clean_msg
        response.contact_sharing_authorized = False
        response.responded_at = now
        create_notification(
            recipient_id=blood_request.requester_id,
            title=f"Donor declined {blood_request.reference_code}",
            message=f"A donor declined blood request {blood_request.reference_code}.",
            notification_type=NOTIF_REQUEST_DECLINED,
            entity_type="blood_request",
            entity_id=blood_request.id,
            entity_ref=blood_request.reference_code,
        )

    elif action == "withdraw":
        if response is None or response.status != RESPONSE_ACCEPTED:
            raise ValueError("Only an accepted response can be withdrawn.")
        response.status = RESPONSE_WITHDRAWN
        response.response_message = clean_msg if clean_msg is not None else response.response_message
        response.contact_sharing_authorized = False
        response.responded_at = now
        db.session.flush()
        remaining_accepted = (
            db.session.query(DonorResponse.id)
            .filter_by(blood_request_id=blood_request.id, status=RESPONSE_ACCEPTED)
            .count()
        )
        if remaining_accepted == 0 and blood_request.status == REQUEST_IN_PROGRESS:
            blood_request.status = REQUEST_PENDING
        create_notification(
            recipient_id=blood_request.requester_id,
            title=f"Donor withdrew from {blood_request.reference_code}",
            message=f"A previously accepted donor withdrew from request {blood_request.reference_code}.",
            notification_type=NOTIF_REQUEST_WITHDRAWN,
            entity_type="blood_request",
            entity_id=blood_request.id,
            entity_ref=blood_request.reference_code,
        )
    else:
        raise ValueError("Invalid response action.")

    db.session.commit()
    return response


def transition_request_status(
    blood_request: BloodRequest,
    new_status: str,
    *,
    reason: str | None = None,
    notify_donors: bool = True,
) -> BloodRequest:
    """Validate and perform a blood request status transition."""
    allowed = VALID_REQUEST_TRANSITIONS.get(blood_request.status, set())
    if new_status not in allowed:
        raise ValueError(
            f"Cannot transition request from '{blood_request.status}' to '{new_status}'."
        )

    blood_request.status = new_status
    if new_status == REQUEST_CANCELLED and reason:
        blood_request.cancellation_reason = reason.strip()[:300]

    if notify_donors and new_status in (REQUEST_CANCELLED, REQUEST_FULFILLED, REQUEST_EXPIRED):
        involved_responses = (
            DonorResponse.query.options(joinedload(DonorResponse.donor))
            .filter(
                DonorResponse.blood_request_id == blood_request.id,
                DonorResponse.status.in_([RESPONSE_PENDING, RESPONSE_ACCEPTED]),
            )
            .all()
        )
        notif_map = {
            REQUEST_CANCELLED: (
                NOTIF_REQUEST_CANCELLED,
                f"Request {blood_request.reference_code} cancelled",
                f"Blood request {blood_request.reference_code} at {blood_request.hospital_name} was cancelled.",
            ),
            REQUEST_FULFILLED: (
                NOTIF_REQUEST_FULFILLED,
                f"Request {blood_request.reference_code} fulfilled",
                f"Blood request {blood_request.reference_code} has been marked as fulfilled. Thank you for your willingness to help.",
            ),
            REQUEST_EXPIRED: (
                NOTIF_REQUEST_EXPIRED,
                f"Request {blood_request.reference_code} expired",
                f"Blood request {blood_request.reference_code} has expired and is no longer active.",
            ),
        }
        ntype, title, msg = notif_map[new_status]
        for resp in involved_responses:
            if resp.donor:
                create_notification(
                    recipient_id=resp.donor.user_id,
                    title=title,
                    message=msg,
                    notification_type=ntype,
                    entity_type="blood_request",
                    entity_id=blood_request.id,
                    entity_ref=blood_request.reference_code,
                )

    db.session.commit()
    return blood_request


def expire_outdated_requests() -> int:
    """Expire all active requests whose expiration timestamp has passed."""
    now = utc_now()
    outdated = BloodRequest.query.filter(
        BloodRequest.status.in_(ACTIVE_REQUEST_STATUSES),
        BloodRequest.expires_at <= now,
    ).all()
    for req in outdated:
        req.status = REQUEST_EXPIRED
        create_notification(
            recipient_id=req.requester_id,
            title=f"Request {req.reference_code} expired",
            message=(
                f"Your blood request ({req.reference_code}) for {req.blood_group} at "
                f"{req.hospital_name} has expired. You may submit a new request if blood is still needed."
            ),
            notification_type=NOTIF_REQUEST_EXPIRED,
            entity_type="blood_request",
            entity_id=req.id,
            entity_ref=req.reference_code,
        )
        involved = (
            DonorResponse.query.options(joinedload(DonorResponse.donor))
            .filter(
                DonorResponse.blood_request_id == req.id,
                DonorResponse.status.in_([RESPONSE_PENDING, RESPONSE_ACCEPTED]),
            )
            .all()
        )
        for resp in involved:
            if resp.donor:
                create_notification(
                    recipient_id=resp.donor.user_id,
                    title=f"Request {req.reference_code} expired",
                    message=f"Blood request {req.reference_code} has expired and is no longer accepting responses.",
                    notification_type=NOTIF_REQUEST_EXPIRED,
                    entity_type="blood_request",
                    entity_id=req.id,
                    entity_ref=req.reference_code,
                )
    if outdated:
        db.session.commit()
    return len(outdated)


def get_public_requests(
    *,
    blood_group: str | None = None,
    province: str | None = None,
    city: str | None = None,
    urgency: str | None = None,
    page: int = 1,
    per_page: int = 12,
):
    """Query privacy-safe active, non-expired public blood requests with emergency prioritization."""
    now = utc_now()
    query = (
        BloodRequest.query.join(User, BloodRequest.requester_id == User.id)
        .filter(
            User.account_status == ACCOUNT_ACTIVE,
            BloodRequest.is_public.is_(True),
            BloodRequest.moderated_hidden.is_(False),
            BloodRequest.status.in_(ACTIVE_REQUEST_STATUSES),
            BloodRequest.expires_at > now,
        )
    )
    cleaned_group = (blood_group or "").strip().upper()
    if cleaned_group in BLOOD_GROUPS:
        query = query.filter(BloodRequest.blood_group == cleaned_group)

    cleaned_province = (province or "").strip()
    if cleaned_province in PROVINCES:
        query = query.filter(BloodRequest.province == cleaned_province)

    cleaned_city = normalize_city(city or "")
    if cleaned_city:
        query = query.filter(func.lower(BloodRequest.city).contains(cleaned_city.lower()))

    cleaned_urgency = (urgency or "").strip().lower()
    if cleaned_urgency in URGENCY_LEVELS:
        query = query.filter(BloodRequest.urgency_level == cleaned_urgency)

    urgency_rank = case(
        (BloodRequest.urgency_level == URGENCY_EMERGENCY, 0),
        (BloodRequest.urgency_level == URGENCY_URGENT, 1),
        else_=2,
    )
    query = query.order_by(urgency_rank, BloodRequest.required_date.asc(), BloodRequest.created_at.desc())
    return query.paginate(page=max(1, page), per_page=max(1, min(per_page, 48)), error_out=False)


def get_active_emergency_requests(limit: int = 6) -> list[BloodRequest]:
    """Return active, non-expired public emergency requests for landing page display."""
    now = utc_now()
    return (
        BloodRequest.query.join(User, BloodRequest.requester_id == User.id)
        .filter(
            User.account_status == ACCOUNT_ACTIVE,
            BloodRequest.is_public.is_(True),
            BloodRequest.moderated_hidden.is_(False),
            BloodRequest.status.in_(ACTIVE_REQUEST_STATUSES),
            BloodRequest.urgency_level == URGENCY_EMERGENCY,
            BloodRequest.expires_at > now,
        )
        .order_by(BloodRequest.required_date.asc(), BloodRequest.created_at.desc())
        .limit(limit)
        .all()
    )
