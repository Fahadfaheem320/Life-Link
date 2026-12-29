"""Secure CLI commands for administration, maintenance, and optional dev seeding."""

from __future__ import annotations

import getpass
import os
from datetime import date, timedelta

import click
from flask import Flask

from app.extensions import db
from app.models.blood_request import BloodRequest, DonorResponse
from app.models.donation import DonationRecord
from app.models.donor import DonorProfile
from app.models.report import Report
from app.models.user import User
from app.services.donation_service import recalculate_donor_stats
from app.services.donor_service import expire_stale_availabilities
from app.services.notification_service import create_notification
from app.services.request_service import calculate_expires_at, expire_outdated_requests
from app.utils.constants import (
    ACCOUNT_ACTIVE,
    AVAILABILITY_AVAILABLE,
    AVAILABILITY_UNAVAILABLE,
    DONATION_COMPLETED,
    DONATION_SCHEDULED,
    NOTIF_NEW_REQUEST,
    REPORT_MISLEADING_REQUEST,
    REPORT_PENDING,
    REQUEST_FULFILLED,
    REQUEST_IN_PROGRESS,
    REQUEST_PENDING,
    RESPONSE_ACCEPTED,
    RESPONSE_PENDING,
    ROLE_ADMIN,
    ROLE_DONOR,
    ROLE_REQUESTER,
    URGENCY_EMERGENCY,
    URGENCY_NORMAL,
    URGENCY_URGENT,
    VISIBILITY_PUBLIC,
)
from app.utils.security import log_audit_event, utc_now
from app.utils.validators import is_valid_phone, validate_email_address, validate_password_strength


def register_cli_commands(app: Flask) -> None:
    """Attach Flask CLI commands to app."""

    @app.cli.command("create-admin")
    @click.option("--name", prompt="Administrator full name", help="Full name of the admin user.")
    @click.option("--email", prompt="Administrator email", help="Unique email address.")
    @click.option("--phone", prompt="Administrator phone", help="Contact phone number.")
    @click.option(
        "--password-env",
        default=None,
        help="Optional environment variable name holding the admin password (avoids shell history).",
    )
    def create_admin_command(name: str, email: str, phone: str, password_env: str | None) -> None:
        """Securely create an administrator account (never via public registration)."""
        ok, clean_email = validate_email_address(email)
        if not ok:
            raise click.ClickException(f"Invalid email: {clean_email}")
        if not is_valid_phone(phone):
            raise click.ClickException("Invalid phone number (10–15 digits required).")
        if User.query.filter_by(email=clean_email).first():
            raise click.ClickException(f"An account with email '{clean_email}' already exists.")

        if password_env:
            password = os.getenv(password_env, "")
            if not password:
                raise click.ClickException(f"Environment variable '{password_env}' is empty or unset.")
        else:
            password = getpass.getpass("Administrator password (hidden): ")
            confirm = getpass.getpass("Confirm password (hidden): ")
            if password != confirm:
                raise click.ClickException("Passwords do not match.")

        violations = validate_password_strength(password)
        if violations:
            raise click.ClickException("Weak password: " + " ".join(violations))

        admin = User(
            full_name=name.strip(),
            email=clean_email,
            phone=phone.strip(),
            role=ROLE_ADMIN,
            account_status=ACCOUNT_ACTIVE,
            terms_accepted_at=utc_now(),
        )
        admin.set_password(password)
        db.session.add(admin)
        db.session.flush()
        log_audit_event(
            action="admin.created_cli",
            entity_type="user",
            entity_id=admin.id,
            summary=f"Administrator account created via CLI for {clean_email}",
            actor_id=admin.id,
        )
        db.session.commit()
        click.echo(f"Administrator account created successfully (id={admin.id}, email={clean_email}).")

    @app.cli.command("expire-requests")
    def expire_requests_command() -> None:
        """Expire all active blood requests whose expiration time has passed."""
        count = expire_outdated_requests()
        click.echo(f"Expired {count} outdated blood request(s).")

    @app.cli.command("expire-availability")
    @click.option("--days", type=int, default=None, help="Override configured stale availability days.")
    def expire_availability_command(days: int | None) -> None:
        """Set stale 'available' donor profiles to unavailable and notify them."""
        count = expire_stale_availabilities(stale_days=days)
        click.echo(f"Updated {count} stale donor availability record(s) to unavailable.")

    @app.cli.command("seed-demo")
    @click.option(
        "--confirm-fictional",
        is_flag=True,
        help="Confirm you want fictional sample data for local development/testing only.",
    )
    def seed_demo_command(confirm_fictional: bool) -> None:
        """Populate optional fictional sample records (blocked in production)."""
        if app.config.get("ENV") == "production" or (
            os.getenv("FLASK_ENV", "development").lower() == "production" and not app.debug
        ):
            raise click.ClickException("seed-demo is refused in production mode.")
        if not confirm_fictional:
            raise click.ClickException("Pass --confirm-fictional to load fictional development data.")

        demo_password = os.getenv("LIFELINK_DEMO_PASSWORD")
        if not demo_password:
            raise click.ClickException(
                "Set LIFELINK_DEMO_PASSWORD in your environment before running seed-demo (no hardcoded passwords)."
            )
        violations = validate_password_strength(demo_password)
        if violations:
            raise click.ClickException("LIFELINK_DEMO_PASSWORD weak: " + " ".join(violations))

        if User.query.filter_by(email="donor.demo@example.test").first():
            click.echo("Fictional demo dataset already exists; skipping duplicates.")
            return

        now = utc_now()
        today = date.today()

        fictional_donors = [
            ("Ayesha Khan", "donor.demo@example.test", "+923001110001", "O+", "Khyber Pakhtunkhwa", "Peshawar", "Hayatabad", AVAILABILITY_AVAILABLE, 25),
            ("Bilal Ahmed", "bilal.demo@example.test", "+923001110002", "A+", "Punjab", "Lahore", "Gulberg", AVAILABILITY_AVAILABLE, 18),
            ("Sana Malik", "sana.demo@example.test", "+923001110003", "B+", "Islamabad Capital Territory", "Islamabad", "F-8", AVAILABILITY_AVAILABLE, 12),
            ("Usman Tariq", "usman.demo@example.test", "+923001110004", "O-", "Khyber Pakhtunkhwa", "Mardan", "Sheikh Maltoon", AVAILABILITY_AVAILABLE, 9),
            ("Hira Siddiqui", "hira.demo@example.test", "+923001110005", "AB+", "Sindh", "Karachi", "Clifton", AVAILABILITY_AVAILABLE, 40),
            ("Kamran Afridi", "kamran.demo@example.test", "+923001110006", "A-", "Khyber Pakhtunkhwa", "Charsadda", "Sardaryab Road", AVAILABILITY_UNAVAILABLE, 55),
            ("Zainab Riaz", "zainab.demo@example.test", "+923001110007", "B-", "Punjab", "Rawalpindi", "Satellite Town", AVAILABILITY_AVAILABLE, 7),
            ("Faisal Qureshi", "faisal.demo@example.test", "+923001110008", "AB-", "Balochistan", "Quetta", "Jinnah Town", AVAILABILITY_AVAILABLE, 32),
            ("Maham Nawaz", "maham.demo@example.test", "+923001110009", "O+", "Punjab", "Multan", "Cantt", AVAILABILITY_AVAILABLE, 64),
            ("Hamza Yusuf", "hamza.demo@example.test", "+923001110010", "A+", "Khyber Pakhtunkhwa", "Abbottabad", "Supply", AVAILABILITY_UNAVAILABLE, 90),
        ]

        donor_profiles: list[DonorProfile] = []
        for idx, (fname, email, phone, bg, prov, city, area, avail, age_days) in enumerate(fictional_donors):
            user = User(
                full_name=fname,
                email=email,
                phone=phone,
                role=ROLE_DONOR,
                account_status=ACCOUNT_ACTIVE,
                terms_accepted_at=now - timedelta(days=age_days),
                created_at=now - timedelta(days=age_days),
            )
            user.set_password(demo_password)
            db.session.add(user)
            db.session.flush()
            dp = DonorProfile(
                user_id=user.id,
                blood_group=bg,
                province=prov,
                city=city,
                general_area=area,
                availability_status=avail,
                availability_updated_at=now - timedelta(hours=(idx + 1) * 5),
                bio="Fictional sample donor profile for local development and visual verification.",
                contact_sharing_consent=(idx % 2 == 0),
                show_donation_count=True,
                profile_visibility=VISIBILITY_PUBLIC,
                created_at=now - timedelta(days=age_days),
            )
            db.session.add(dp)
            db.session.flush()
            donor_profiles.append(dp)

        req_user = User(
            full_name="Tariq Mahmood",
            email="requester.demo@example.test",
            phone="+923002220001",
            role=ROLE_REQUESTER,
            account_status=ACCOUNT_ACTIVE,
            terms_accepted_at=now - timedelta(days=30),
            created_at=now - timedelta(days=30),
        )
        req_user.set_password(demo_password)
        db.session.add(req_user)
        db.session.flush()

        # Sample fictional blood requests
        req_specs = [
            ("REQ-DEMO-EM01", "Patient A.K.", "O-", 2, "Lady Reading Hospital", "Khyber Pakhtunkhwa", "Peshawar", URGENCY_EMERGENCY, today + timedelta(days=1), REQUEST_PENDING),
            ("REQ-DEMO-EM02", "Ward 3-B", "A+", 1, "Shaukat Khanum Hospital", "Punjab", "Lahore", URGENCY_EMERGENCY, today + timedelta(days=1), REQUEST_IN_PROGRESS),
            ("REQ-DEMO-UR01", "Patient M.S.", "B+", 2, "PIMS Hospital", "Islamabad Capital Territory", "Islamabad", URGENCY_URGENT, today + timedelta(days=2), REQUEST_PENDING),
            ("REQ-DEMO-NR01", "Patient Z.H.", "O+", 1, "Aga Khan University Hospital", "Sindh", "Karachi", URGENCY_NORMAL, today + timedelta(days=4), REQUEST_FULFILLED),
        ]
        created_reqs: list[BloodRequest] = []
        for ref, pat, bg, units, hosp, prov, city, urg, rdate, status in req_specs:
            r = BloodRequest(
                reference_code=ref,
                requester_id=req_user.id,
                patient_reference=pat,
                blood_group=bg,
                units_required=units,
                hospital_name=hosp,
                province=prov,
                city=city,
                urgency_level=urg,
                required_date=rdate,
                additional_info="Fictional development sample request. Please coordinate with hospital blood bank.",
                is_public=True,
                status=status,
                expires_at=calculate_expires_at(rdate, urg),
                created_at=now - timedelta(days=2),
            )
            db.session.add(r)
            db.session.flush()
            created_reqs.append(r)

        # Donor responses
        db.session.add(
            DonorResponse(
                blood_request_id=created_reqs[1].id,
                donor_id=donor_profiles[1].id,
                status=RESPONSE_ACCEPTED,
                contact_sharing_authorized=True,
                response_message="Available to visit the blood bank today.",
                responded_at=now - timedelta(hours=3),
            )
        )
        db.session.add(
            DonorResponse(
                blood_request_id=created_reqs[0].id,
                donor_id=donor_profiles[0].id,
                status=RESPONSE_PENDING,
                is_direct_request=True,
            )
        )

        # Sample donation history across recent months
        for offset_days, dp, hosp, city, st in [
            (10, donor_profiles[0], "Hayatabad Medical Complex", "Peshawar", DONATION_COMPLETED),
            (45, donor_profiles[0], "Lady Reading Hospital", "Peshawar", DONATION_COMPLETED),
            (75, donor_profiles[1], "Jinnah Hospital", "Lahore", DONATION_COMPLETED),
            (105, donor_profiles[2], "PIMS Hospital", "Islamabad", DONATION_COMPLETED),
            (14, donor_profiles[3], "Mardan Medical Complex", "Mardan", DONATION_COMPLETED),
            (2, donor_profiles[1], "Shaukat Khanum Hospital", "Lahore", DONATION_SCHEDULED),
        ]:
            drec = DonationRecord(
                donor_id=dp.id,
                blood_request_id=created_reqs[1].id if st == DONATION_SCHEDULED else None,
                donation_date=today - timedelta(days=offset_days) if st == DONATION_COMPLETED else today + timedelta(days=1),
                hospital_name=hosp,
                city=city,
                status=st,
                donor_confirmed_at=now if st == DONATION_COMPLETED else None,
                requester_confirmed_at=now if st == DONATION_COMPLETED else None,
                confirmed_at=now if st == DONATION_COMPLETED else None,
                created_by_id=req_user.id,
            )
            db.session.add(drec)

        db.session.flush()
        for dp in donor_profiles:
            recalculate_donor_stats(dp)

        create_notification(
            recipient_id=donor_profiles[0].user_id,
            title="EMERGENCY: O- Blood Request in Peshawar",
            message="Fictional sample notification: Request REQ-DEMO-EM01 needs O- blood at Lady Reading Hospital.",
            notification_type=NOTIF_NEW_REQUEST,
            entity_type="blood_request",
            entity_id=created_reqs[0].id,
            entity_ref=created_reqs[0].reference_code,
        )

        db.session.add(
            Report(
                reporter_id=donor_profiles[0].user_id,
                category=REPORT_MISLEADING_REQUEST,
                target_request_id=created_reqs[2].id,
                description="Fictional sample moderation report for admin workflow verification.",
                status=REPORT_PENDING,
            )
        )

        db.session.commit()
        click.echo(
            "Loaded fictional development dataset (10 donors, 1 requester, 4 requests, 6 donations, 1 report). "
            "Use the email addresses ending in @example.test with your LIFELINK_DEMO_PASSWORD."
        )
