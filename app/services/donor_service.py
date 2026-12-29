"""Donor profile, availability, privacy, and stale-availability policy service."""

from __future__ import annotations

from datetime import timedelta

from flask import current_app

from app.extensions import db
from app.models.blood_request import BloodRequest, DonorResponse
from app.models.donor import DonorProfile
from app.models.user import User
from app.services.notification_service import create_notification
from app.utils.constants import (
    ACCOUNT_ACTIVE,
    AVAILABILITY_AVAILABLE,
    AVAILABILITY_UNAVAILABLE,
    NOTIF_ACCOUNT_UPDATE,
    RESPONSE_ACCEPTED,
    ROLE_ADMIN,
    VISIBILITY_HIDDEN,
    VISIBILITY_PUBLIC,
    VISIBILITY_REGISTERED,
)
from app.utils.security import utc_now
from app.utils.validators import normalize_city


def update_donor_profile(
    donor_profile: DonorProfile,
    *,
    full_name: str,
    phone: str,
    blood_group: str,
    province: str,
    city: str,
    general_area: str | None = None,
    bio: str | None = None,
    availability_status: str | None = None,
    profile_visibility: str | None = None,
    contact_sharing_consent: bool | None = None,
    show_donation_count: bool | None = None,
) -> DonorProfile:
    """Persist donor profile edits cleanly within a transaction."""
    user = donor_profile.user
    user.full_name = full_name.strip()
    user.phone = phone.strip()

    donor_profile.blood_group = blood_group.strip().upper()
    donor_profile.province = province.strip()
    donor_profile.city = normalize_city(city)
    donor_profile.general_area = (general_area or "").strip() or None
    donor_profile.bio = (bio or "").strip() or None

    if availability_status in (AVAILABILITY_AVAILABLE, AVAILABILITY_UNAVAILABLE):
        if donor_profile.availability_status != availability_status:
            donor_profile.availability_status = availability_status
            donor_profile.availability_updated_at = utc_now()
        elif donor_profile.availability_updated_at is None:
            donor_profile.availability_updated_at = utc_now()

    if profile_visibility in (VISIBILITY_PUBLIC, VISIBILITY_REGISTERED, VISIBILITY_HIDDEN):
        donor_profile.profile_visibility = profile_visibility
    if contact_sharing_consent is not None:
        donor_profile.contact_sharing_consent = bool(contact_sharing_consent)
    if show_donation_count is not None:
        donor_profile.show_donation_count = bool(show_donation_count)

    db.session.commit()
    return donor_profile


def set_availability(donor_profile: DonorProfile, status: str) -> DonorProfile:
    """Update donor availability status and refresh availability_updated_at."""
    if status not in (AVAILABILITY_AVAILABLE, AVAILABILITY_UNAVAILABLE):
        raise ValueError("Invalid availability status.")
    donor_profile.availability_status = status
    donor_profile.availability_updated_at = utc_now()
    db.session.commit()
    return donor_profile


def update_privacy_settings(
    donor_profile: DonorProfile,
    *,
    profile_visibility: str,
    contact_sharing_consent: bool,
    show_donation_count: bool,
) -> DonorProfile:
    if profile_visibility not in (VISIBILITY_PUBLIC, VISIBILITY_REGISTERED, VISIBILITY_HIDDEN):
        raise ValueError("Invalid profile visibility setting.")
    donor_profile.profile_visibility = profile_visibility
    donor_profile.contact_sharing_consent = bool(contact_sharing_consent)
    donor_profile.show_donation_count = bool(show_donation_count)
    db.session.commit()
    return donor_profile


def can_view_donor_profile(donor_profile: DonorProfile, viewer: User | None) -> bool:
    """Check whether viewer is permitted to see a donor's privacy-safe profile."""
    if donor_profile.user is None:
        return False
    is_authenticated = viewer is not None and viewer.is_authenticated
    if is_authenticated and (viewer.id == donor_profile.user_id or viewer.role == ROLE_ADMIN):
        return True
    if donor_profile.user.account_status != ACCOUNT_ACTIVE:
        return False
    if donor_profile.profile_visibility == VISIBILITY_HIDDEN:
        return False
    if donor_profile.profile_visibility == VISIBILITY_REGISTERED and not is_authenticated:
        return False
    return True


def can_view_donor_contact(donor_profile: DonorProfile, viewer: User | None) -> bool:
    """Contact details are private unless owner, admin, or explicitly authorized on accepted request."""
    if viewer is None or not viewer.is_authenticated:
        return False
    if viewer.id == donor_profile.user_id or viewer.role == ROLE_ADMIN:
        return True
    authorized_response = (
        db.session.query(DonorResponse.id)
        .join(BloodRequest, DonorResponse.blood_request_id == BloodRequest.id)
        .filter(
            DonorResponse.donor_id == donor_profile.id,
            BloodRequest.requester_id == viewer.id,
            DonorResponse.status == RESPONSE_ACCEPTED,
            DonorResponse.contact_sharing_authorized.is_(True),
        )
        .first()
    )
    return authorized_response is not None


def expire_stale_availabilities(stale_days: int | None = None) -> int:
    """Mark stale 'available' donors as unavailable and notify them to refresh status."""
    days = stale_days if stale_days is not None else current_app.config.get("AVAILABILITY_STALE_DAYS", 30)
    cutoff = utc_now() - timedelta(days=days)
    stale_profiles = (
        DonorProfile.query.join(User, DonorProfile.user_id == User.id)
        .filter(
            User.account_status == ACCOUNT_ACTIVE,
            DonorProfile.availability_status == AVAILABILITY_AVAILABLE,
            DonorProfile.availability_updated_at < cutoff,
        )
        .all()
    )
    now = utc_now()
    for profile in stale_profiles:
        profile.availability_status = AVAILABILITY_UNAVAILABLE
        profile.availability_updated_at = now
        create_notification(
            recipient_id=profile.user_id,
            title="Availability status paused",
            message=(
                f"Your donor availability had not been updated for more than {days} days, "
                "so it was set to Unavailable. Update it anytime from your dashboard when ready."
            ),
            notification_type=NOTIF_ACCOUNT_UPDATE,
            entity_type="donor_profile",
            entity_id=profile.id,
        )
    if stale_profiles:
        db.session.commit()
    return len(stale_profiles)
