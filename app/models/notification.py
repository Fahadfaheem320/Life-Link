"""In-app notification model."""

from __future__ import annotations

from sqlalchemy import Index

from app.extensions import db
from app.models.base import UTCDateTime
from app.utils.security import utc_now


class Notification(db.Model):
    """Persistent user-scoped notification."""

    __tablename__ = "notifications"
    __table_args__ = (
        Index("ix_notification_recipient_unread", "recipient_id", "is_read", "created_at"),
    )

    id = db.Column(db.Integer, primary_key=True)
    recipient_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title = db.Column(db.String(140), nullable=False)
    message = db.Column(db.String(500), nullable=False)
    notification_type = db.Column(db.String(40), nullable=False, index=True)
    entity_type = db.Column(db.String(40), nullable=True)
    entity_id = db.Column(db.Integer, nullable=True)
    entity_ref = db.Column(db.String(64), nullable=True)

    is_read = db.Column(db.Boolean, nullable=False, default=False, index=True)
    read_at = db.Column(UTCDateTime(), nullable=True)
    created_at = db.Column(UTCDateTime(), nullable=False, default=utc_now, index=True)

    recipient = db.relationship("User", back_populates="notifications")

    def __repr__(self) -> str:
        return f"<Notification id={self.id} recipient={self.recipient_id} read={self.is_read}>"
