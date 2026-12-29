"""Database-level donor search, filtering, sorting, and pagination service."""

from __future__ import annotations

from sqlalchemy import case, func
from sqlalchemy.orm import joinedload

from app.extensions import db
from app.models.donor import DonorProfile
from app.models.user import User
from app.utils.constants import (
    ACCOUNT_ACTIVE,
    AVAILABILITY_AVAILABLE,
    AVAILABILITY_UNAVAILABLE,
    BLOOD_GROUPS,
    PROVINCE_CITIES,
    PROVINCES,
    ROLE_DONOR,
    VISIBILITY_PUBLIC,
    VISIBILITY_REGISTERED,
)
from app.utils.validators import normalize_city

ALLOWED_SORTS = {
    "recent": "Recently updated availability",
    "available_first": "Available donors first",
    "name": "Name (A-Z)",
    "donations": "Confirmed donations",
}


def search_donors(
    *,
    blood_group: str | None = None,
    province: str | None = None,
    city: str | None = None,
    availability: str | None = None,
    query_text: str | None = None,
    sort_by: str = "recent",
    page: int = 1,
    per_page: int = 12,
    is_authenticated: bool = False,
):
    """Search active, visible donor profiles without exposing private contact details."""
    allowed_visibilities = [VISIBILITY_PUBLIC]
    if is_authenticated:
        allowed_visibilities.append(VISIBILITY_REGISTERED)

    query = (
        DonorProfile.query.join(User, DonorProfile.user_id == User.id)
        .options(joinedload(DonorProfile.user))
        .filter(
            User.account_status == ACCOUNT_ACTIVE,
            User.role == ROLE_DONOR,
            DonorProfile.profile_visibility.in_(allowed_visibilities),
        )
    )

    cleaned_group = (blood_group or "").strip().upper()
    if cleaned_group in BLOOD_GROUPS:
        query = query.filter(DonorProfile.blood_group == cleaned_group)

    cleaned_province = (province or "").strip()
    if cleaned_province in PROVINCES:
        query = query.filter(DonorProfile.province == cleaned_province)

    cleaned_city = normalize_city(city or "")
    if cleaned_city:
        query = query.filter(func.lower(DonorProfile.city).contains(cleaned_city.lower()))

    cleaned_avail = (availability or "").strip().lower()
    if cleaned_avail in (AVAILABILITY_AVAILABLE, AVAILABILITY_UNAVAILABLE):
        query = query.filter(DonorProfile.availability_status == cleaned_avail)

    cleaned_q = (query_text or "").strip()
    if cleaned_q:
        needle = f"%{cleaned_q.lower()}%"
        query = query.filter(func.lower(User.full_name).like(needle))

    sort_key = sort_by if sort_by in ALLOWED_SORTS else "recent"
    if sort_key == "available_first":
        avail_rank = case((DonorProfile.availability_status == AVAILABILITY_AVAILABLE, 0), else_=1)
        query = query.order_by(avail_rank, DonorProfile.availability_updated_at.desc())
    elif sort_key == "name":
        query = query.order_by(func.lower(User.full_name).asc(), DonorProfile.id.asc())
    elif sort_key == "donations":
        # Avoid leaking donation counts of donors who opted out of displaying them
        visible_count = case(
            (DonorProfile.show_donation_count.is_(True), DonorProfile.total_confirmed_donations),
            else_=-1,
        )
        query = query.order_by(visible_count.desc(), DonorProfile.availability_updated_at.desc())
    else:
        query = query.order_by(DonorProfile.availability_updated_at.desc(), DonorProfile.id.desc())

    safe_page = max(1, page)
    safe_per_page = max(1, min(per_page, 48))
    return query.paginate(page=safe_page, per_page=safe_per_page, error_out=False)


def get_city_options(province: str | None = None) -> list[str]:
    """Return merged list of suggested cities and active donor cities for filtering."""
    suggested: set[str] = set()
    if province and province in PROVINCE_CITIES:
        suggested.update(PROVINCE_CITIES[province])
    else:
        for cities in PROVINCE_CITIES.values():
            suggested.update(cities)

    q = (
        db.session.query(DonorProfile.city)
        .join(User, DonorProfile.user_id == User.id)
        .filter(User.account_status == ACCOUNT_ACTIVE)
    )
    if province and province in PROVINCES:
        q = q.filter(DonorProfile.province == province)

    db_cities = {row[0] for row in q.distinct().all() if row[0]}
    return sorted(suggested | db_cities, key=lambda c: c.lower())
