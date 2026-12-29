"""Donation history record model with multi-participant confirmation tracking."""

from __future__ import annotations

from sqlalchemy import CheckConstraint, UniqueConstraint

from app.extensions import db
from app.models.base import UTCDateTime
from app.utils.constants import (
    DONATION_SCHEDULED,
    DONATION_STATUS_LABELS,
    DONATION_STATUSES,
)
from app.utils.security import utc_now


class DonationRecord(db.Model):
    """Tracks scheduled, completed, and cancelled blood donations."""

    __tablename__ = "donation_records"
    __table_args__ = (
        CheckConstraint(f"status IN {DONATION_STATUSES!r}", name="valid_donation_status"),
        UniqueConstraint("donor_id", "blood_request_id", name="uq_donation_donor_request"),
    )

    id = db.Column(db.Integer, primary_key=True)
    donor_id = db.Column(
        db.Integer,
        db.ForeignKey("donor_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    blood_request_id = db.Column(
        db.Integer,
        db.ForeignKey("blood_requests.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    donation_date = db.Column(db.Date, nullable=False, index=True)
    hospital_name = db.Column(db.String(140), nullable=False)
    city = db.Column(db.String(80), nullable=True)
    status = db.Column(db.String(20), nullable=False, default=DONATION_SCHEDULED, index=True)
    notes = db.Column(db.String(400), nullable=True)

    # Dual-participant confirmation (or audited administrator confirmation)
    donor_confirmed_at = db.Column(UTCDateTime(), nullable=True)
    requester_confirmed_at = db.Column(UTCDateTime(), nullable=True)
    admin_confirmed_at = db.Column(UTCDateTime(), nullable=True)
    confirmed_at = db.Column(UTCDateTime(), nullable=True)

    created_by_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at = db.Column(UTCDateTime(), nullable=False, default=utc_now, index=True)
    updated_at = db.Column(UTCDateTime(), nullable=False, default=utc_now, onupdate=utc_now)

    # Relationships
    donor = db.relationship("DonorProfile", back_populates="donations")
    blood_request = db.relationship("BloodRequest", back_populates="donations")
    created_by = db.relationship("User", foreign_keys=[created_by_id])

    @property
    def status_label(self) -> str:
        return DONATION_STATUS_LABELS.get(self.status, self.status.title())

    def __repr__(self) -> str:
        return f"<DonationRecord id={self.id} donor={self.donor_id} status={self.status}>"
