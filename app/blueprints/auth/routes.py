"""Authentication, registration, password management, and admin-assisted recovery routes."""

from __future__ import annotations

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_user, logout_user

from app.blueprints.auth.forms import (
    AccountRecoveryRequestForm,
    ChangePasswordForm,
    DonorRegisterForm,
    LoginForm,
    RequesterRegisterForm,
    ResetPasswordForm,
)
from app.extensions import db
from app.models.donor import DonorProfile
from app.models.user import User
from app.services.notification_service import create_notification
from app.utils.constants import (
    ACCOUNT_ACTIVE,
    ACCOUNT_DEACTIVATED,
    ACCOUNT_DELETION_REQUESTED,
    ACCOUNT_SUSPENDED,
    NOTIF_ACCOUNT_UPDATE,
    ROLE_ADMIN,
    ROLE_DONOR,
    ROLE_REQUESTER,
    VISIBILITY_PUBLIC,
)
from app.utils.decorators import active_account_required
from app.utils.security import (
    clear_rate_limit,
    get_client_ip,
    hash_token,
    is_rate_limited,
    is_safe_redirect_url,
    log_audit_event,
    record_rate_limit_hit,
    utc_now,
)
from app.utils.validators import normalize_city, normalize_email, validate_email_address

auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated and current_user.account_status == ACCOUNT_ACTIVE:
        return redirect(url_for(current_user.get_dashboard_endpoint()))

    form = LoginForm()
    if form.validate_on_submit():
        ok, clean_email = validate_email_address(form.email.data)
        if not ok:
            flash("Enter a valid email address.", "danger")
            return render_template("auth/login.html", form=form), 400

        ip = get_client_ip(request)
        rate_key = f"{ip}:{clean_email}"
        max_attempts = int(current_app.config.get("LOGIN_RATE_LIMIT_MAX", 10))
        window = int(current_app.config.get("LOGIN_RATE_LIMIT_WINDOW_SECONDS", 900))

        if is_rate_limited("login", rate_key, max_attempts, window):
            log_audit_event(
                action="auth.login_rate_limited",
                entity_type="auth",
                summary=f"Login rate limit triggered for {clean_email}",
                details={"ip": ip},
                commit=True,
            )
            abort(429)

        user = User.query.filter_by(email=clean_email).first()
        if user is None or not user.check_password(form.password.data or ""):
            record_rate_limit_hit("login", rate_key)
            flash("Invalid email address or password.", "danger")
            return render_template("auth/login.html", form=form), 401

        if user.account_status == ACCOUNT_SUSPENDED:
            flash(
                "This account has been suspended by an administrator. Contact support for review.",
                "danger",
            )
            return render_template("auth/login.html", form=form), 403
        if user.account_status in (ACCOUNT_DEACTIVATED, ACCOUNT_DELETION_REQUESTED):
            flash(
                "This account is deactivated or pending deletion. Contact an administrator if you need restoration.",
                "warning",
            )
            return render_template("auth/login.html", form=form), 403

        clear_rate_limit("login", rate_key)
        user.last_login_at = utc_now()
        if user.role == ROLE_ADMIN:
            log_audit_event(
                action="auth.admin_login",
                entity_type="user",
                entity_id=user.id,
                summary=f"Administrator signed in ({user.email})",
                actor_id=user.id,
            )
        db.session.commit()

        login_user(user, remember=bool(form.remember_me.data))
        flash(f"Welcome back, {user.full_name}.", "success")

        next_page = request.args.get("next")
        if next_page and is_safe_redirect_url(next_page):
            return redirect(next_page)
        return redirect(url_for(user.get_dashboard_endpoint()))

    return render_template("auth/login.html", form=form)


@auth_bp.route("/logout", methods=["POST"])
def logout():
    if current_user.is_authenticated:
        if current_user.role == ROLE_ADMIN:
            log_audit_event(
                action="auth.admin_logout",
                entity_type="user",
                entity_id=current_user.id,
                summary=f"Administrator signed out ({current_user.email})",
                actor_id=current_user.id,
                commit=True,
            )
        logout_user()
    flash("You have been signed out safely.", "info")
    return redirect(url_for("main.index"))


@auth_bp.route("/register/donor", methods=["GET", "POST"])
def register_donor():
    if current_user.is_authenticated:
        return redirect(url_for(current_user.get_dashboard_endpoint()))

    form = DonorRegisterForm()
    if form.validate_on_submit():
        clean_email = normalize_email(form.email.data)
        if User.query.filter_by(email=clean_email).first():
            form.email.errors.append("An account with this email address already exists.")
            return render_template("auth/register_donor.html", form=form), 400

        now = utc_now()
        user = User(
            full_name=form.full_name.data.strip(),
            email=clean_email,
            phone=form.phone.data.strip(),
            role=ROLE_DONOR,
            account_status=ACCOUNT_ACTIVE,
            terms_accepted_at=now,
            last_login_at=now,
        )
        user.set_password(form.password.data)
        db.session.add(user)
        db.session.flush()

        profile = DonorProfile(
            user_id=user.id,
            blood_group=form.blood_group.data.strip().upper(),
            province=form.province.data.strip(),
            city=normalize_city(form.city.data),
            general_area=(form.general_area.data or "").strip() or None,
            availability_status=form.availability_status.data,
            availability_updated_at=now,
            contact_sharing_consent=bool(form.contact_sharing_consent.data),
            profile_visibility=VISIBILITY_PUBLIC,
            show_donation_count=True,
        )
        db.session.add(profile)
        create_notification(
            recipient_id=user.id,
            title="Welcome to LifeLink",
            message=(
                "Thank you for registering as a blood donor. Remember that availability is "
                "self-reported and final eligibility is always screened by medical professionals."
            ),
            notification_type=NOTIF_ACCOUNT_UPDATE,
            entity_type="donor_profile",
            entity_id=profile.id,
        )
        db.session.commit()

        login_user(user)
        flash("Your donor account has been created. Welcome to LifeLink!", "success")
        return redirect(url_for("donor.dashboard"))

    return render_template("auth/register_donor.html", form=form)


@auth_bp.route("/register/requester", methods=["GET", "POST"])
def register_requester():
    if current_user.is_authenticated:
        return redirect(url_for(current_user.get_dashboard_endpoint()))

    form = RequesterRegisterForm()
    if form.validate_on_submit():
        clean_email = normalize_email(form.email.data)
        if User.query.filter_by(email=clean_email).first():
            form.email.errors.append("An account with this email address already exists.")
            return render_template("auth/register_requester.html", form=form), 400

        now = utc_now()
        user = User(
            full_name=form.full_name.data.strip(),
            email=clean_email,
            phone=form.phone.data.strip(),
            role=ROLE_REQUESTER,
            account_status=ACCOUNT_ACTIVE,
            terms_accepted_at=now,
            last_login_at=now,
        )
        user.set_password(form.password.data)
        db.session.add(user)
        db.session.flush()
        create_notification(
            recipient_id=user.id,
            title="Welcome to LifeLink",
            message=(
                "You can now search available donors and submit blood requests. In emergencies, "
                "always contact the hospital blood bank or emergency services directly."
            ),
            notification_type=NOTIF_ACCOUNT_UPDATE,
            entity_type="account",
            entity_id=user.id,
        )
        db.session.commit()

        login_user(user)
        flash("Your requester account has been created.", "success")
        return redirect(url_for("requester.dashboard"))

    return render_template("auth/register_requester.html", form=form)


@auth_bp.route("/account-recovery", methods=["GET", "POST"])
def account_recovery():
    """Administrator-assisted recovery request (does NOT simulate reset emails)."""
    form = AccountRecoveryRequestForm()
    submitted = False
    if form.validate_on_submit():
        ip = get_client_ip(request)
        if is_rate_limited("recovery", ip, 5, 3600):
            abort(429)
        record_rate_limit_hit("recovery", ip)

        clean_email = normalize_email(form.email.data)
        user = User.query.filter_by(email=clean_email).first()
        if user is not None:
            user.recovery_requested_at = utc_now()
            user.recovery_note = (form.note.data or "").strip()[:400] or None
            admins = User.query.filter_by(role=ROLE_ADMIN, account_status=ACCOUNT_ACTIVE).all()
            for admin in admins:
                create_notification(
                    recipient_id=admin.id,
                    title="Account recovery request",
                    message=(
                        f"User account #{user.id} requested administrator-assisted account recovery. "
                        "Verify identity out-of-band before issuing a reset link."
                    ),
                    notification_type=NOTIF_ACCOUNT_UPDATE,
                    entity_type="account",
                    entity_id=user.id,
                )
            log_audit_event(
                action="auth.recovery_requested",
                entity_type="user",
                entity_id=user.id,
                summary=f"Recovery request logged for user #{user.id}",
                actor_id=None,
            )
            db.session.commit()
        submitted = True
        flash(
            "If an account matches that email, your recovery request has been queued for "
            "administrator review. No automated email was sent because email delivery is not configured.",
            "info",
        )

    return render_template("auth/account_recovery.html", form=form, submitted=submitted)


@auth_bp.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token: str):
    """Consume a single-use administrator-issued password recovery token."""
    token_hash = hash_token(token or "")
    now = utc_now()
    user = User.query.filter(
        User.recovery_token_hash == token_hash,
        User.recovery_token_expires_at > now,
    ).first()
    if user is None:
        flash("This recovery link is invalid or has expired.", "danger")
        return redirect(url_for("auth.account_recovery"))

    form = ResetPasswordForm()
    if form.validate_on_submit():
        user.set_password(form.password.data)
        user.recovery_token_hash = None
        user.recovery_token_expires_at = None
        user.recovery_requested_at = None
        user.recovery_note = None
        log_audit_event(
            action="auth.password_reset_completed",
            entity_type="user",
            entity_id=user.id,
            summary=f"Password reset completed via single-use recovery token for user #{user.id}",
            actor_id=user.id,
        )
        db.session.commit()
        flash("Your password has been updated. Please sign in with your new password.", "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/reset_password.html", form=form)


@auth_bp.route("/change-password", methods=["GET", "POST"])
@active_account_required
def change_password():
    form = ChangePasswordForm()
    if form.validate_on_submit():
        if not current_user.check_password(form.current_password.data or ""):
            form.current_password.errors.append("Current password is incorrect.")
            return render_template("auth/change_password.html", form=form), 400
        if form.current_password.data == form.new_password.data:
            form.new_password.errors.append("New password must differ from your current password.")
            return render_template("auth/change_password.html", form=form), 400

        current_user.set_password(form.new_password.data)
        log_audit_event(
            action="auth.password_changed",
            entity_type="user",
            entity_id=current_user.id,
            summary=f"User #{current_user.id} changed their password",
            actor_id=current_user.id,
        )
        db.session.commit()
        flash("Your password has been updated successfully.", "success")
        return redirect(url_for(current_user.get_dashboard_endpoint()))

    return render_template("auth/change_password.html", form=form)
