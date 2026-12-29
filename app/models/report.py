"""Abuse and moderation report model."""

from __future__ import annotations

from sqlalchemy import CheckConstraint

from app.extensions import db
from app.models.base import UTCDateTime
from app.utils.constants import (
    REPORT_CATEGORIES,
    REPORT_CATEGORY_LABELS,
    REPORT_PENDING,
    REPORT_STATUS_LABELS,
    REPORT_STATUSES,
)
from app.utils.security import utc_now


class Report(db.Model):
    """User-submitted report for suspicious accounts, requests, or abusive behavior."""

    __tablename__ = "reports"
    __table_args__ = (
        CheckConstraint(f"category IN {REPORT_CATEGORIES!r}", name="valid_report_category"),
        CheckConstraint(f"status IN {REPORT_STATUSES!r}", name="valid_report_status"),
        CheckConstraint(
            "target_user_id IS NOT NULL OR target_request_id IS NOT NULL",
            name="report_has_target",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    reporter_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    category = db.Column(db.String(40), nullable=False, index=True)
    target_user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    target_request_id = db.Column(
        db.Integer,
        db.ForeignKey("blood_requests.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    description = db.Column(db.String(1000), nullable=False)
    status = db.Column(db.String(24), nullable=False, default=REPORT_PENDING, index=True)
    resolution_notes = db.Column(db.String(800), nullable=True)
    resolved_by_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    resolved_at = db.Column(UTCDateTime(), nullable=True)
    created_at = db.Column(UTCDateTime(), nullable=False, default=utc_now, index=True)
    updated_at = db.Column(UTCDateTime(), nullable=False, default=utc_now, onupdate=utc_now)

    reporter = db.relationship("User", foreign_keys=[reporter_id])
    target_user = db.relationship("User", foreign_keys=[target_user_id])
    target_request = db.relationship("BloodRequest", foreign_keys=[target_request_id])
    resolved_by = db.relationship("User", foreign_keys=[resolved_by_id])

    @property
    def category_label(self) -> str:
        return REPORT_CATEGORY_LABELS.get(self.category, self.category.replace("_", " ").title())

    @property
    def status_label(self) -> str:
        return REPORT_STATUS_LABELS.get(self.status, self.status.title())

    def __repr__(self) -> str:
        return f"<Report id={self.id} category={self.category} status={self.status}>"
