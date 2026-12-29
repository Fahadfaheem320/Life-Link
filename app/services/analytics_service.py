"""Database-backed statistics, Chart.js analytics payloads, and safe CSV exports."""

from __future__ import annotations

import csv
import io
from datetime import date, datetime, time, timezone

from sqlalchemy import func

from app.extensions import db
from app.models.blood_request import BloodRequest
from app.models.donation import DonationRecord
from app.models.donor import DonorProfile
from app.models.report import Report
from app.models.user import User
from app.utils.constants import (
    ACCOUNT_ACTIVE,
    ACTIVE_REQUEST_STATUSES,
    AVAILABILITY_AVAILABLE,
    AVAILABILITY_UNAVAILABLE,
    BLOOD_GROUPS,
    DONATION_COMPLETED,
    REPORT_PENDING,
    REQUEST_FULFILLED,
    REQUEST_STATUS_LABELS,
    REQUEST_STATUSES,
    ROLE_DONOR,
    URGENCY_EMERGENCY,
    URGENCY_LABELS,
    URGENCY_LEVELS,
)
from app.utils.security import sanitize_csv_cell, utc_now


def _month_series(count: int = 6) -> list[tuple[int, int]]:
    today = date.today()
    keys: list[tuple[int, int]] = []
    year, month = today.year, today.month
    for _ in range(count):
        keys.append((year, month))
        month -= 1
        if month == 0:
            month = 12
            year -= 1
    keys.reverse()
    return keys


def _dt_bounds(
    start_date: date | None, end_date: date | None
) -> tuple[datetime | None, datetime | None]:
    start_dt = (
        datetime.combine(start_date, time.min, tzinfo=timezone.utc) if start_date else None
    )
    end_dt = (
        datetime.combine(end_date, time.max, tzinfo=timezone.utc) if end_date else None
    )
    return start_dt, end_dt


def get_public_stats() -> dict[str, int]:
    """Return strictly real database counts for public landing page metrics."""
    now = utc_now()
    registered_donors = (
        db.session.query(func.count(DonorProfile.id))
        .join(User, DonorProfile.user_id == User.id)
        .filter(User.account_status == ACCOUNT_ACTIVE, User.role == ROLE_DONOR)
        .scalar()
        or 0
    )
    available_donors = (
        db.session.query(func.count(DonorProfile.id))
        .join(User, DonorProfile.user_id == User.id)
        .filter(
            User.account_status == ACCOUNT_ACTIVE,
            User.role == ROLE_DONOR,
            DonorProfile.availability_status == AVAILABILITY_AVAILABLE,
        )
        .scalar()
        or 0
    )
    completed_donations = (
        db.session.query(func.count(DonationRecord.id))
        .filter(DonationRecord.status == DONATION_COMPLETED)
        .scalar()
        or 0
    )
    active_requests = (
        db.session.query(func.count(BloodRequest.id))
        .join(User, BloodRequest.requester_id == User.id)
        .filter(
            User.account_status == ACCOUNT_ACTIVE,
            BloodRequest.is_public.is_(True),
            BloodRequest.moderated_hidden.is_(False),
            BloodRequest.status.in_(ACTIVE_REQUEST_STATUSES),
            BloodRequest.expires_at > now,
        )
        .scalar()
        or 0
    )
    return {
        "registered_donors": int(registered_donors),
        "available_donors": int(available_donors),
        "completed_donations": int(completed_donations),
        "active_requests": int(active_requests),
    }


def get_admin_overview_stats() -> dict[str, int]:
    """Return real-time administrator KPI card metrics."""
    now = utc_now()
    total_users = db.session.query(func.count(User.id)).scalar() or 0
    registered_donors = db.session.query(func.count(DonorProfile.id)).scalar() or 0
    available_donors = (
        db.session.query(func.count(DonorProfile.id))
        .join(User, DonorProfile.user_id == User.id)
        .filter(
            User.account_status == ACCOUNT_ACTIVE,
            DonorProfile.availability_status == AVAILABILITY_AVAILABLE,
        )
        .scalar()
        or 0
    )
    active_requests = (
        db.session.query(func.count(BloodRequest.id))
        .filter(
            BloodRequest.status.in_(ACTIVE_REQUEST_STATUSES),
            BloodRequest.expires_at > now,
        )
        .scalar()
        or 0
    )
    emergency_requests = (
        db.session.query(func.count(BloodRequest.id))
        .filter(
            BloodRequest.status.in_(ACTIVE_REQUEST_STATUSES),
            BloodRequest.urgency_level == URGENCY_EMERGENCY,
            BloodRequest.expires_at > now,
        )
        .scalar()
        or 0
    )
    confirmed_donations = (
        db.session.query(func.count(DonationRecord.id))
        .filter(DonationRecord.status == DONATION_COMPLETED)
        .scalar()
        or 0
    )
    pending_reports = (
        db.session.query(func.count(Report.id)).filter(Report.status == REPORT_PENDING).scalar() or 0
    )
    return {
        "total_users": int(total_users),
        "registered_donors": int(registered_donors),
        "available_donors": int(available_donors),
        "active_requests": int(active_requests),
        "emergency_requests": int(emergency_requests),
        "confirmed_donations": int(confirmed_donations),
        "pending_reports": int(pending_reports),
    }


def get_analytics_payload(
    *, start_date: date | None = None, end_date: date | None = None, months: int = 6
) -> dict:
    """Return real aggregated chart datasets suitable for Chart.js."""
    start_dt, end_dt = _dt_bounds(start_date, end_date)

    # 1. Blood group distribution (donors)
    bg_query = db.session.query(DonorProfile.blood_group, func.count(DonorProfile.id)).join(
        User, DonorProfile.user_id == User.id
    )
    if start_dt:
        bg_query = bg_query.filter(DonorProfile.created_at >= start_dt)
    if end_dt:
        bg_query = bg_query.filter(DonorProfile.created_at <= end_dt)
    bg_map = {bg: 0 for bg in BLOOD_GROUPS}
    for bg, cnt in bg_query.group_by(DonorProfile.blood_group).all():
        if bg in bg_map:
            bg_map[bg] = int(cnt)

    # 2. Availability split
    av_query = db.session.query(DonorProfile.availability_status, func.count(DonorProfile.id)).join(
        User, DonorProfile.user_id == User.id
    )
    av_query = av_query.filter(User.account_status == ACCOUNT_ACTIVE)
    av_map = {AVAILABILITY_AVAILABLE: 0, AVAILABILITY_UNAVAILABLE: 0}
    for status, cnt in av_query.group_by(DonorProfile.availability_status).all():
        if status in av_map:
            av_map[status] = int(cnt)

    # 3. Monthly donor registrations
    month_keys = _month_series(months)
    month_labels = [date(y, m, 1).strftime("%b %Y") for (y, m) in month_keys]
    reg_buckets = {k: 0 for k in month_keys}
    first_dt = datetime(month_keys[0][0], month_keys[0][1], 1, tzinfo=timezone.utc)
    reg_q = db.session.query(DonorProfile.created_at).filter(DonorProfile.created_at >= first_dt)
    if start_dt and start_dt > first_dt:
        reg_q = reg_q.filter(DonorProfile.created_at >= start_dt)
    if end_dt:
        reg_q = reg_q.filter(DonorProfile.created_at <= end_dt)
    for (created_at,) in reg_q.all():
        if created_at:
            key = (created_at.year, created_at.month)
            if key in reg_buckets:
                reg_buckets[key] += 1

    # 4. Monthly confirmed donations
    don_buckets = {k: 0 for k in month_keys}
    first_date = date(month_keys[0][0], month_keys[0][1], 1)
    don_q = db.session.query(DonationRecord.donation_date).filter(
        DonationRecord.status == DONATION_COMPLETED,
        DonationRecord.donation_date >= first_date,
    )
    if start_date and start_date > first_date:
        don_q = don_q.filter(DonationRecord.donation_date >= start_date)
    if end_date:
        don_q = don_q.filter(DonationRecord.donation_date <= end_date)
    for (don_date,) in don_q.all():
        if don_date:
            key = (don_date.year, don_date.month)
            if key in don_buckets:
                don_buckets[key] += 1

    # 5. Request status distribution
    rs_q = db.session.query(BloodRequest.status, func.count(BloodRequest.id))
    if start_dt:
        rs_q = rs_q.filter(BloodRequest.created_at >= start_dt)
    if end_dt:
        rs_q = rs_q.filter(BloodRequest.created_at <= end_dt)
    rs_map = {s: 0 for s in REQUEST_STATUSES}
    for st, cnt in rs_q.group_by(BloodRequest.status).all():
        if st in rs_map:
            rs_map[st] = int(cnt)

    # 6. Request urgency distribution
    ur_q = db.session.query(BloodRequest.urgency_level, func.count(BloodRequest.id))
    if start_dt:
        ur_q = ur_q.filter(BloodRequest.created_at >= start_dt)
    if end_dt:
        ur_q = ur_q.filter(BloodRequest.created_at <= end_dt)
    ur_map = {u: 0 for u in URGENCY_LEVELS}
    for urg, cnt in ur_q.group_by(BloodRequest.urgency_level).all():
        if urg in ur_map:
            ur_map[urg] = int(cnt)

    total_reqs = sum(rs_map.values())
    fulfillment_rate = round((rs_map[REQUEST_FULFILLED] / total_reqs) * 100, 1) if total_reqs else 0.0

    return {
        "blood_groups": {"labels": list(BLOOD_GROUPS), "counts": [bg_map[g] for g in BLOOD_GROUPS]},
        "availability": {
            "labels": ["Available", "Unavailable"],
            "counts": [av_map[AVAILABILITY_AVAILABLE], av_map[AVAILABILITY_UNAVAILABLE]],
        },
        "registrations": {"labels": month_labels, "counts": [reg_buckets[k] for k in month_keys]},
        "donations": {"labels": month_labels, "counts": [don_buckets[k] for k in month_keys]},
        "request_status": {
            "labels": [REQUEST_STATUS_LABELS[s] for s in REQUEST_STATUSES],
            "counts": [rs_map[s] for s in REQUEST_STATUSES],
        },
        "request_urgency": {
            "labels": [URGENCY_LABELS[u] for u in URGENCY_LEVELS],
            "counts": [ur_map[u] for u in URGENCY_LEVELS],
        },
        "totals": {
            "donors_in_range": sum(bg_map.values()),
            "requests_in_range": total_reqs,
            "donations_in_range": sum(don_buckets.values()),
            "fulfillment_rate": fulfillment_rate,
        },
    }


def build_analytics_csv(
    report_type: str, *, start_date: date | None = None, end_date: date | None = None
) -> tuple[str, str]:
    """Generate privacy-safe aggregate CSV reports with formula-injection protection."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    payload = get_analytics_payload(start_date=start_date, end_date=end_date, months=12)

    if report_type == "requests_summary":
        writer.writerow(["Status", "Count"])
        for label, count in zip(
            payload["request_status"]["labels"], payload["request_status"]["counts"], strict=True
        ):
            writer.writerow([sanitize_csv_cell(label), count])
        writer.writerow([])
        writer.writerow(["Urgency Level", "Count"])
        for label, count in zip(
            payload["request_urgency"]["labels"], payload["request_urgency"]["counts"], strict=True
        ):
            writer.writerow([sanitize_csv_cell(label), count])
        return "lifelink_requests_summary.csv", buf.getvalue()

    if report_type == "donations_monthly":
        writer.writerow(["Month", "Confirmed Donations", "New Donor Registrations"])
        for label, don_c, reg_c in zip(
            payload["donations"]["labels"],
            payload["donations"]["counts"],
            payload["registrations"]["counts"],
            strict=True,
        ):
            writer.writerow([sanitize_csv_cell(label), don_c, reg_c])
        return "lifelink_monthly_activity.csv", buf.getvalue()

    if report_type == "donors_by_city":
        writer.writerow(["Province", "City", "Registered Active Donors", "Available Donors"])
        rows = (
            db.session.query(
                DonorProfile.province,
                DonorProfile.city,
                func.count(DonorProfile.id),
                func.sum(
                    func.case((DonorProfile.availability_status == AVAILABILITY_AVAILABLE, 1), else_=0)
                ),
            )
            .join(User, DonorProfile.user_id == User.id)
            .filter(User.account_status == ACCOUNT_ACTIVE)
            .group_by(DonorProfile.province, DonorProfile.city)
            .order_by(DonorProfile.province, DonorProfile.city)
            .all()
        )
        for prov, city, total, avail in rows:
            writer.writerow(
                [sanitize_csv_cell(prov), sanitize_csv_cell(city), int(total or 0), int(avail or 0)]
            )
        return "lifelink_donors_by_city.csv", buf.getvalue()

    # Default: blood_groups
    writer.writerow(["Blood Group", "Donor Count"])
    for label, count in zip(
        payload["blood_groups"]["labels"], payload["blood_groups"]["counts"], strict=True
    ):
        writer.writerow([sanitize_csv_cell(label), count])
    return "lifelink_blood_group_distribution.csv", buf.getvalue()
