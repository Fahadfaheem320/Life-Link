"""Audit log and persistent rate-limit event models."""

from __future__ import annotations

from sqlalchemy import Index

from app.extensions import db
from app.models.base import UTCDateTime
from app.utils.security import utc_now


class AuditLog(db.Model):
    """Immutable audit record for administrative and security-relevant events."""

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_action_created", "action", "created_at"),
        Index("ix_audit_entity", "entity_type", "entity_id"),
    )

    id = db.Column(db.Integer, primary_key=True)
    actor_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    action = db.Column(db.String(80), nullable=False, index=True)
    entity_type = db.Column(db.String(60), nullable=False, index=True)
    entity_id = db.Column(db.String(64), nullable=True)
    summary = db.Column(db.String(300), nullable=False)
    details_json = db.Column(db.Text, nullable=True)
    ip_address = db.Column(db.String(64), nullable=True)
    created_at = db.Column(UTCDateTime(), nullable=False, default=utc_now, index=True)

    actor = db.relationship("User", foreign_keys=[actor_id])

    def __repr__(self) -> str:
        return f"<AuditLog id={self.id} action={self.action} entity={self.entity_type}>"


class RateLimitEvent(db.Model):
    """Lightweight database-backed rate-limit event log."""

    __tablename__ = "rate_limit_events"
    __table_args__ = (
        Index("ix_rate_limit_lookup", "bucket", "key", "created_at"),
    )

    id = db.Column(db.Integer, primary_key=True)
    bucket = db.Column(db.String(50), nullable=False)
    key = db.Column(db.String(120), nullable=False)
    created_at = db.Column(UTCDateTime(), nullable=False, default=utc_now)

    def __repr__(self) -> str:
        return f"<RateLimitEvent bucket={self.bucket}>"
