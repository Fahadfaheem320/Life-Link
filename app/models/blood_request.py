"""Blood request and donor response models."""

from __future__ import annotations

from sqlalchemy import CheckConstraint, Index, UniqueConstraint

from app.extensions import db
from app.models.base import UTCDateTime
from app.utils.constants import (
    ACTIVE_REQUEST_STATUSES,
    BLOOD_GROUPS,
    REQUEST_PENDING,
    REQUEST_STATUS_LABELS,
    REQUEST_STATUSES,
    RESPONSE_PENDING,
    RESPONSE_STATUS_LABELS,
    RESPONSE_STATUSES,
    URGENCY_LABELS,
    URGENCY_LEVELS,
    URGENCY_NORMAL,
)
from app.utils.security import utc_now


class BloodRequest(db.Model):
    """A blood donation request created by an authenticated requester."""

    __tablename__ = "blood_requests"
    __table_args__ = (
        CheckConstraint(f"blood_group IN {BLOOD_GROUPS!r}", name="valid_request_blood_group"),
        CheckConstraint(f"urgency_level IN {URGENCY_LEVELS!r}", name="valid_request_urgency"),
        CheckConstraint(f"status IN {REQUEST_STATUSES!r}", name="valid_request_status"),
        CheckConstraint("units_required >= 1 AND units_required <= 20", name="valid_units_range"),
        Index("ix_request_active_urgency", "status", "urgency_level", "expires_at"),
        Index("ix_request_location", "province", "city", "blood_group"),
    )

    id = db.Column(db.Integer, primary_key=True)
    reference_code = db.Column(db.String(32), unique=True, nullable=False, index=True)
    requester_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    patient_reference = db.Column(db.String(40), nullable=False)
    blood_group = db.Column(db.String(4), nullable=False, index=True)
    units_required = db.Column(db.Integer, nullable=False, default=1)
    hospital_name = db.Column(db.String(140), nullable=False)
    city = db.Column(db.String(80), nullable=False, index=True)
    province = db.Column(db.String(80), nullable=False, index=True)
    urgency_level = db.Column(db.String(20), nullable=False, default=URGENCY_NORMAL, index=True)
    required_date = db.Column(db.Date, nullable=False, index=True)
    additional_info = db.Column(db.String(800), nullable=True)

    is_public = db.Column(db.Boolean, nullable=False, default=True, index=True)
    moderated_hidden = db.Column(db.Boolean, nullable=False, default=False)
    status = db.Column(db.String(20), nullable=False, default=REQUEST_PENDING, index=True)
    cancellation_reason = db.Column(db.String(300), nullable=True)

    created_at = db.Column(UTCDateTime(), nullable=False, default=utc_now, index=True)
    updated_at = db.Column(UTCDateTime(), nullable=False, default=utc_now, onupdate=utc_now)
    expires_at = db.Column(UTCDateTime(), nullable=False, index=True)

    # Relationships
    requester = db.relationship(
        "User", back_populates="blood_requests", foreign_keys=[requester_id]
    )
    responses = db.relationship(
        "DonorResponse",
        back_populates="blood_request",
        lazy="dynamic",
        cascade="all, delete-orphan",
    )
    donations = db.relationship(
        "DonationRecord",
        back_populates="blood_request",
        lazy="dynamic",
    )

    @property
    def is_expired_by_time(self) -> bool:
        return self.expires_at is not None and self.expires_at <= utc_now()

    @property
    def is_active(self) -> bool:
        return self.status in ACTIVE_REQUEST_STATUSES and not self.is_expired_by_time

    @property
    def status_label(self) -> str:
        return REQUEST_STATUS_LABELS.get(self.status, self.status.replace("_", " ").title())

    @property
    def urgency_label(self) -> str:
        return URGENCY_LABELS.get(self.urgency_level, self.urgency_level.title())

    def __repr__(self) -> str:
        return f"<BloodRequest ref={self.reference_code} group={self.blood_group} status={self.status}>"


class DonorResponse(db.Model):
    """A donor's response (or direct invitation) for a specific BloodRequest."""

    __tablename__ = "donor_responses"
    __table_args__ = (
        UniqueConstraint("blood_request_id", "donor_id", name="uq_response_request_donor"),
        CheckConstraint(f"status IN {RESPONSE_STATUSES!r}", name="valid_response_status"),
    )

    id = db.Column(db.Integer, primary_key=True)
    blood_request_id = db.Column(
        db.Integer,
        db.ForeignKey("blood_requests.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    donor_id = db.Column(
        db.Integer,
        db.ForeignKey("donor_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status = db.Column(db.String(20), nullable=False, default=RESPONSE_PENDING, index=True)
    is_direct_request = db.Column(db.Boolean, nullable=False, default=False)
    response_message = db.Column(db.String(500), nullable=True)
    contact_sharing_authorized = db.Column(db.Boolean, nullable=False, default=False)

    responded_at = db.Column(UTCDateTime(), nullable=True)
    created_at = db.Column(UTCDateTime(), nullable=False, default=utc_now, index=True)
    updated_at = db.Column(UTCDateTime(), nullable=False, default=utc_now, onupdate=utc_now)

    # Relationships
    blood_request = db.relationship("BloodRequest", back_populates="responses")
    donor = db.relationship("DonorProfile", back_populates="responses")

    @property
    def status_label(self) -> str:
        return RESPONSE_STATUS_LABELS.get(self.status, self.status.title())

    def __repr__(self) -> str:
        return f"<DonorResponse req={self.blood_request_id} donor={self.donor_id} status={self.status}>"
