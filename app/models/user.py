"""User account model supporting Donor, Requester, and Administrator roles."""

from __future__ import annotations

from flask_login import UserMixin
from sqlalchemy import CheckConstraint
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db
from app.models.base import UTCDateTime
from app.utils.constants import (
    ACCOUNT_ACTIVE,
    ACCOUNT_STATUS_LABELS,
    ACCOUNT_STATUSES,
    ROLE_ADMIN,
    ROLE_DONOR,
    ROLE_LABELS,
    ROLE_REQUESTER,
    USER_ROLES,
)
from app.utils.security import utc_now


class User(UserMixin, db.Model):
    """Platform user account."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            f"role IN {USER_ROLES!r}",
            name="valid_user_role",
        ),
        CheckConstraint(
            f"account_status IN {ACCOUNT_STATUSES!r}",
            name="valid_account_status",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(180), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    phone = db.Column(db.String(32), nullable=False)
    role = db.Column(db.String(20), nullable=False, index=True, default=ROLE_REQUESTER)
    account_status = db.Column(db.String(30), nullable=False, index=True, default=ACCOUNT_ACTIVE)

    terms_accepted_at = db.Column(UTCDateTime(), nullable=True)
    last_login_at = db.Column(UTCDateTime(), nullable=True)
    deactivation_reason = db.Column(db.String(300), nullable=True)
    deletion_requested_at = db.Column(UTCDateTime(), nullable=True)

    # Administrator-assisted recovery (used when email delivery is not configured)
    recovery_requested_at = db.Column(UTCDateTime(), nullable=True)
    recovery_note = db.Column(db.String(400), nullable=True)
    recovery_token_hash = db.Column(db.String(64), nullable=True, index=True)
    recovery_token_expires_at = db.Column(UTCDateTime(), nullable=True)

    created_at = db.Column(UTCDateTime(), nullable=False, default=utc_now, index=True)
    updated_at = db.Column(UTCDateTime(), nullable=False, default=utc_now, onupdate=utc_now)

    # Relationships
    donor_profile = db.relationship(
        "DonorProfile",
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
    )
    blood_requests = db.relationship(
        "BloodRequest",
        back_populates="requester",
        foreign_keys="BloodRequest.requester_id",
        lazy="dynamic",
    )
    notifications = db.relationship(
        "Notification",
        back_populates="recipient",
        lazy="dynamic",
        cascade="all, delete-orphan",
    )

    def set_password(self, raw_password: str) -> None:
        """Hash and store password using Werkzeug scrypt/pbkdf2."""
        self.password_hash = generate_password_hash(raw_password)

    def check_password(self, raw_password: str) -> bool:
        """Verify plaintext password against stored hash."""
        return check_password_hash(self.password_hash, raw_password)

    @property
    def is_active(self) -> bool:
        """Flask-Login hook: only active accounts remain authenticated."""
        return self.account_status == ACCOUNT_ACTIVE

    @property
    def is_donor(self) -> bool:
        return self.role == ROLE_DONOR

    @property
    def is_requester(self) -> bool:
        return self.role == ROLE_REQUESTER

    @property
    def is_admin(self) -> bool:
        return self.role == ROLE_ADMIN

    @property
    def role_label(self) -> str:
        return ROLE_LABELS.get(self.role, self.role.title())

    @property
    def status_label(self) -> str:
        return ACCOUNT_STATUS_LABELS.get(self.account_status, self.account_status.title())

    @property
    def initials(self) -> str:
        parts = [p for p in (self.full_name or "").strip().split() if p]
        if not parts:
            return "LL"
        if len(parts) == 1:
            return parts[0][:2].upper()
        return (parts[0][0] + parts[-1][0]).upper()

    def get_dashboard_endpoint(self) -> str:
        if self.role == ROLE_ADMIN:
            return "admin.dashboard"
        if self.role == ROLE_DONOR:
            return "donor.dashboard"
        return "requester.dashboard"

    def __repr__(self) -> str:
        return f"<User id={self.id} role={self.role} status={self.account_status}>"
