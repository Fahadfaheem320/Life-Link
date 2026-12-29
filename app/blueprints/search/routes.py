"""Public blood donor search and privacy-safe donor profile routes."""

from __future__ import annotations

from flask import Blueprint, abort, current_app, jsonify, render_template, request
from flask_login import current_user

from app.extensions import db
from app.models.donor import DonorProfile
from app.services.donor_service import can_view_donor_contact, can_view_donor_profile
from app.services.search_service import ALLOWED_SORTS, get_city_options, search_donors

search_bp = Blueprint("search", __name__)


@search_bp.route("/donors")
def donors():
    """Search and filter available active blood donors."""
    blood_group = (request.args.get("blood_group") or "").strip().upper()
    province = (request.args.get("province") or "").strip()
    city = (request.args.get("city") or "").strip()
    availability = (request.args.get("availability") or "").strip().lower()
    query_text = (request.args.get("q") or "").strip()
    sort_by = (request.args.get("sort") or "recent").strip()
    if sort_by not in ALLOWED_SORTS:
        sort_by = "recent"
    page = request.args.get("page", 1, type=int) or 1
    per_page = int(current_app.config.get("ITEMS_PER_PAGE", 12))

    pagination = search_donors(
        blood_group=blood_group,
        province=province,
        city=city,
        availability=availability,
        query_text=query_text,
        sort_by=sort_by,
        page=page,
        per_page=per_page,
        is_authenticated=current_user.is_authenticated,
    )
    cities = get_city_options(province if province else None)
    stale_days = int(current_app.config.get("AVAILABILITY_STALE_DAYS", 30))

    filters = {
        "blood_group": blood_group,
        "province": province,
        "city": city,
        "availability": availability,
        "q": query_text,
        "sort": sort_by,
    }
    return render_template(
        "search/donors.html",
        pagination=pagination,
        donors=pagination.items,
        cities=cities,
        filters=filters,
        sort_options=ALLOWED_SORTS,
        stale_days=stale_days,
        has_filters=any([blood_group, province, city, availability, query_text]),
    )


@search_bp.route("/donors/<int:donor_id>")
def donor_profile(donor_id: int):
    """Display privacy-safe public profile for a blood donor."""
    profile = db.session.get(DonorProfile, donor_id)
    if profile is None or not can_view_donor_profile(profile, current_user):
        abort(404)

    show_contact = can_view_donor_contact(profile, current_user)
    show_count = bool(
        profile.show_donation_count
        or (
            current_user.is_authenticated
            and (current_user.id == profile.user_id or current_user.is_admin)
        )
    )
    stale_days = int(current_app.config.get("AVAILABILITY_STALE_DAYS", 30))
    return render_template(
        "search/donor_profile.html",
        donor=profile,
        show_contact=show_contact,
        show_count=show_count,
        is_stale=profile.is_availability_stale(stale_days),
        stale_days=stale_days,
    )


@search_bp.route("/api/cities")
def cities_json():
    """Return suggested and active donor cities for a given province."""
    province = (request.args.get("province") or "").strip()
    return jsonify({"cities": get_city_options(province if province else None)})
