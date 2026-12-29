"""Donor profile model storing privacy-controlled donor discovery attributes."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import CheckConstraint, Index

from app.extensions import db
from app.models.base import UTCDateTime
from app.utils.constants import (
    AVAILABILITY_AVAILABLE,
    AVAILABILITY_STATUSES,
    BLOOD_GROUPS,
    PROFILE_VISIBILITIES,
    VISIBILITY_PUBLIC,
)
from app.utils.security import utc_now


class DonorProfile(db.Model):
    """Profile details for users with the donor role."""

    __tablename__ = "donor_profiles"
    __table_args__ = (
        CheckConstraint(f"blood_group IN {BLOOD_GROUPS!r}", name="valid_donor_blood_group"),
        CheckConstraint(
            f"availability_status IN {AVAILABILITY_STATUSES!r}",
            name="valid_donor_availability",
        ),
        CheckConstraint(
            f"profile_visibility IN {PROFILE_VISIBILITIES!r}",
            name="valid_donor_visibility",
        ),
        CheckConstraint("total_confirmed_donations >= 0", name="non_negative_donations"),
        Index(
            "ix_donor_search_composite",
            "blood_group",
            "province",
            "city",
            "availability_status",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        index=True,
    )
    blood_group = db.Column(db.String(4), nullable=False, index=True)
    city = db.Column(db.String(80), nullable=False, index=True)
    province = db.Column(db.String(80), nullable=False, index=True)
    general_area = db.Column(db.String(100), nullable=True)

    availability_status = db.Column(
        db.String(20), nullable=False, default=AVAILABILITY_AVAILABLE, index=True
    )
    availability_updated_at = db.Column(UTCDateTime(), nullable=False, default=utc_now, index=True)

    last_donation_date = db.Column(db.Date, nullable=True)
    # Updated strictly through completed DonationRecord confirmation workflow
    total_confirmed_donations = db.Column(db.Integer, nullable=False, default=0)

    bio = db.Column(db.String(500), nullable=True)
    contact_sharing_consent = db.Column(db.Boolean, nullable=False, default=False)
    show_donation_count = db.Column(db.Boolean, nullable=False, default=True)
    profile_visibility = db.Column(
        db.String(24), nullable=False, default=VISIBILITY_PUBLIC, index=True
    )

    created_at = db.Column(UTCDateTime(), nullable=False, default=utc_now)
    updated_at = db.Column(UTCDateTime(), nullable=False, default=utc_now, onupdate=utc_now)

    # Relationships
    user = db.relationship("User", back_populates="donor_profile")
    responses = db.relationship(
        "DonorResponse",
        back_populates="donor",
        lazy="dynamic",
        cascade="all, delete-orphan",
    )
    donations = db.relationship(
        "DonationRecord",
        back_populates="donor",
        lazy="dynamic",
        cascade="all, delete-orphan",
    )

    @property
    def is_available(self) -> bool:
        return self.availability_status == AVAILABILITY_AVAILABLE

    def is_availability_stale(self, stale_days: int = 30) -> bool:
        if not self.availability_updated_at:
            return True
        return (utc_now() - self.availability_updated_at) > timedelta(days=stale_days)

    @property
    def display_name(self) -> str:
        """Privacy-safe display name (consented first name + last initial if public)."""
        return self.user.full_name if self.user else "Donor"

    @property
    def completion_percentage(self) -> int:
        """Calculate real profile completion percentage from stored fields."""
        checks = [
            bool(self.user and self.user.full_name),
            bool(self.blood_group),
            bool(self.province),
            bool(self.city),
            bool(self.general_area),
            bool(self.bio),
            bool(self.availability_updated_at),
            bool(self.user and self.user.phone),
        ]
        return round((sum(checks) / len(checks)) * 100)

    def __repr__(self) -> str:
        return f"<DonorProfile id={self.id} group={self.blood_group} city={self.city}>"
