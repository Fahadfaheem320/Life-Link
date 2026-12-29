"""Donation scheduling, dual-participant confirmation, and history analytics service."""

from __future__ import annotations

from datetime import date

from sqlalchemy import func

from app.extensions import db
from app.models.blood_request import BloodRequest, DonorResponse
from app.models.donation import DonationRecord
from app.models.donor import DonorProfile
from app.models.user import User
from app.services.notification_service import create_notification
from app.utils.constants import (
    DONATION_CANCELLED,
    DONATION_COMPLETED,
    DONATION_SCHEDULED,
    DONATION_STATUSES,
    NOTIF_DONATION_CANCELLED,
    NOTIF_DONATION_CONFIRMED,
    NOTIF_DONATION_SCHEDULED,
    RESPONSE_ACCEPTED,
    ROLE_ADMIN,
)
from app.utils.security import log_audit_event, utc_now


def recalculate_donor_stats(donor_profile: DonorProfile) -> None:
    """Recalculate confirmed donation totals strictly from completed DonationRecord rows."""
    count_val = (
        db.session.query(func.count(DonationRecord.id))
        .filter(
            DonationRecord.donor_id == donor_profile.id,
            DonationRecord.status == DONATION_COMPLETED,
        )
        .scalar()
        or 0
    )
    last_date = (
        db.session.query(func.max(DonationRecord.donation_date))
        .filter(
            DonationRecord.donor_id == donor_profile.id,
            DonationRecord.status == DONATION_COMPLETED,
        )
        .scalar()
    )
    donor_profile.total_confirmed_donations = int(count_val)
    donor_profile.last_donation_date = last_date


def schedule_donation(
    *,
    blood_request: BloodRequest,
    donor_profile: DonorProfile,
    donation_date: date,
    hospital_name: str,
    city: str | None,
    notes: str | None,
    actor: User,
) -> DonationRecord:
    """Schedule a donation record tied to an accepted response without incrementing completed counts."""
    if actor.role != ROLE_ADMIN and actor.id != blood_request.requester_id:
        raise PermissionError("Only the requester or an administrator can schedule a donation.")

    accepted = DonorResponse.query.filter_by(
        blood_request_id=blood_request.id,
        donor_id=donor_profile.id,
        status=RESPONSE_ACCEPTED,
    ).first()
    if accepted is None:
        raise ValueError("A donation can only be scheduled after the donor accepts the request.")

    existing = DonationRecord.query.filter_by(
        blood_request_id=blood_request.id,
        donor_id=donor_profile.id,
    ).first()
    if existing is not None:
        raise ValueError("A donation record already exists for this donor and blood request.")

    record = DonationRecord(
        donor_id=donor_profile.id,
        blood_request_id=blood_request.id,
        donation_date=donation_date,
        hospital_name=(hospital_name or blood_request.hospital_name).strip()[:140],
        city=(city or blood_request.city).strip()[:80],
        status=DONATION_SCHEDULED,
        notes=(notes or "").strip()[:400] or None,
        created_by_id=actor.id,
    )
    db.session.add(record)
    db.session.flush()

    create_notification(
        recipient_id=donor_profile.user_id,
        title=f"Donation scheduled ({blood_request.reference_code})",
        message=(
            f"A donation appointment was scheduled at {record.hospital_name} on "
            f"{record.donation_date}. Confirm completion after donation at the hospital."
        ),
        notification_type=NOTIF_DONATION_SCHEDULED,
        entity_type="donation",
        entity_id=record.id,
        entity_ref=blood_request.reference_code,
    )
    db.session.commit()
    return record


def confirm_donation(record: DonationRecord, actor: User) -> tuple[DonationRecord, bool]:
    """Record participant confirmation; transition to completed only when dual-confirmed or admin-confirmed."""
    if record.status == DONATION_CANCELLED:
        raise ValueError("Cancelled donation records cannot be confirmed.")
    if record.status == DONATION_COMPLETED:
        return record, True

    now = utc_now()
    donor_user_id = record.donor.user_id
    requester_user_id = record.blood_request.requester_id if record.blood_request else None

    if actor.role == ROLE_ADMIN:
        record.admin_confirmed_at = now
        completed = True
        log_audit_event(
            action="donation.admin_confirm",
            entity_type="donation_record",
            entity_id=record.id,
            summary=f"Administrator confirmed completion of donation #{record.id}",
            actor_id=actor.id,
            details={"donor_id": record.donor_id, "blood_request_id": record.blood_request_id},
        )
    elif actor.id == donor_user_id:
        record.donor_confirmed_at = now
        completed = record.requester_confirmed_at is not None
    elif requester_user_id is not None and actor.id == requester_user_id:
        record.requester_confirmed_at = now
        completed = record.donor_confirmed_at is not None
    else:
        raise PermissionError("You are not authorized to confirm this donation.")

    if completed:
        record.status = DONATION_COMPLETED
        record.confirmed_at = now
        db.session.flush()
        recalculate_donor_stats(record.donor)
        create_notification(
            recipient_id=donor_user_id,
            title="Donation completed & confirmed",
            message=(
                f"Your donation at {record.hospital_name} ({record.donation_date}) has been "
                "confirmed as completed and added to your donation history."
            ),
            notification_type=NOTIF_DONATION_CONFIRMED,
            entity_type="donation",
            entity_id=record.id,
        )
        if requester_user_id:
            create_notification(
                recipient_id=requester_user_id,
                title="Donation confirmed",
                message=(
                    f"The donation at {record.hospital_name} ({record.donation_date}) has been "
                    "confirmed by all required participants."
                ),
                notification_type=NOTIF_DONATION_CONFIRMED,
                entity_type="donation",
                entity_id=record.id,
            )
    else:
        # Prompt the counterpart to complete confirmation
        counterpart_id = requester_user_id if actor.id == donor_user_id else donor_user_id
        if counterpart_id:
            create_notification(
                recipient_id=counterpart_id,
                title="Donation confirmation pending",
                message=(
                    f"The other participant confirmed the donation at {record.hospital_name} "
                    f"({record.donation_date}). Please confirm once completed."
                ),
                notification_type=NOTIF_DONATION_SCHEDULED,
                entity_type="donation",
                entity_id=record.id,
            )

    db.session.commit()
    return record, completed


def cancel_donation(record: DonationRecord, actor: User, reason: str = "") -> DonationRecord:
    """Cancel a scheduled donation record cleanly."""
    donor_user_id = record.donor.user_id
    requester_user_id = record.blood_request.requester_id if record.blood_request else None
    is_authorized = (
        actor.role == ROLE_ADMIN or actor.id == donor_user_id or actor.id == requester_user_id
    )
    if not is_authorized:
        raise PermissionError("You are not authorized to cancel this donation.")
    if record.status != DONATION_SCHEDULED and actor.role != ROLE_ADMIN:
        raise ValueError("Only scheduled donations can be cancelled.")

    previous_status = record.status
    record.status = DONATION_CANCELLED
    if reason:
        cleaned = reason.strip()[:200]
        record.notes = f"{record.notes + ' | ' if record.notes else ''}Cancelled: {cleaned}"[:400]

    db.session.flush()
    if previous_status == DONATION_COMPLETED:
        recalculate_donor_stats(record.donor)

    notify_targets = {donor_user_id}
    if requester_user_id:
        notify_targets.add(requester_user_id)
    notify_targets.discard(actor.id)
    for target_id in notify_targets:
        create_notification(
            recipient_id=target_id,
            title="Scheduled donation cancelled",
            message=f"The scheduled donation at {record.hospital_name} ({record.donation_date}) was cancelled.",
            notification_type=NOTIF_DONATION_CANCELLED,
            entity_type="donation",
            entity_id=record.id,
        )
    db.session.commit()
    return record


def admin_correct_donation(
    record: DonationRecord,
    *,
    new_status: str,
    donation_date: date,
    hospital_name: str,
    notes: str | None,
    admin_user: User,
) -> DonationRecord:
    """Perform an audited administrator correction on a donation record."""
    if new_status not in DONATION_STATUSES:
        raise ValueError("Invalid donation status.")

    before = {
        "status": record.status,
        "donation_date": record.donation_date.isoformat(),
        "hospital_name": record.hospital_name,
    }
    record.status = new_status
    record.donation_date = donation_date
    record.hospital_name = hospital_name.strip()[:140]
    record.notes = (notes or "").strip()[:400] or None
    if new_status == DONATION_COMPLETED and not record.confirmed_at:
        now = utc_now()
        record.admin_confirmed_at = now
        record.confirmed_at = now
    elif new_status != DONATION_COMPLETED:
        record.confirmed_at = None

    db.session.flush()
    recalculate_donor_stats(record.donor)

    log_audit_event(
        action="donation.admin_correct",
        entity_type="donation_record",
        entity_id=record.id,
        summary=f"Corrected donation record #{record.id} status {before['status']} -> {new_status}",
        actor_id=admin_user.id,
        details={
            "before": before,
            "after": {
                "status": record.status,
                "donation_date": record.donation_date.isoformat(),
                "hospital_name": record.hospital_name,
            },
        },
    )
    db.session.commit()
    return record


def get_donor_monthly_activity(donor_id: int, months: int = 6) -> dict[str, list]:
    """Return real monthly completed donation counts for a donor's dashboard chart."""
    today = date.today()
    month_keys: list[tuple[int, int]] = []
    year, month = today.year, today.month
    for _ in range(months):
        month_keys.append((year, month))
        month -= 1
        if month == 0:
            month = 12
            year -= 1
    month_keys.reverse()

    start_year, start_month = month_keys[0]
    start_date = date(start_year, start_month, 1)

    records = (
        DonationRecord.query.with_entities(DonationRecord.donation_date)
        .filter(
            DonationRecord.donor_id == donor_id,
            DonationRecord.status == DONATION_COMPLETED,
            DonationRecord.donation_date >= start_date,
        )
        .all()
    )
    buckets: dict[tuple[int, int], int] = {key: 0 for key in month_keys}
    for (don_date,) in records:
        key = (don_date.year, don_date.month)
        if key in buckets:
            buckets[key] += 1

    labels = [date(y, m, 1).strftime("%b %Y") for (y, m) in month_keys]
    counts = [buckets[k] for k in month_keys]
    return {"labels": labels, "counts": counts}
