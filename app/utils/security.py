"""Security utilities: safe redirects, headers, redaction, rate limiting, and audit helpers."""

from __future__ import annotations

import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urljoin, urlparse

from flask import Request, Response, current_app, request

SENSITIVE_KEYS = {
    "password",
    "password_hash",
    "confirm_password",
    "current_password",
    "new_password",
    "secret",
    "secret_key",
    "token",
    "recovery_token",
    "recovery_token_hash",
    "csrf_token",
    "session",
    "authorization",
    "cookie",
}


def utc_now() -> datetime:
    """Return current timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


def generate_secure_token(num_bytes: int = 32) -> str:
    """Generate a URL-safe cryptographically secure random token."""
    return secrets.token_urlsafe(num_bytes)


def hash_token(raw_token: str) -> str:
    """Return SHA-256 hex digest for storing single-use tokens securely."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def is_safe_redirect_url(target: str | None) -> bool:
    """Ensure redirect targets stay strictly on the same origin."""
    if not target:
        return False
    # Block backslash trickery like /\evil.com
    if "\\" in target or target.startswith("//"):
        return False
    ref_url = urlparse(request.host_url)
    test_url = urlparse(urljoin(request.host_url, target))
    return test_url.scheme in ("http", "https") and ref_url.netloc == test_url.netloc


def get_client_ip(req: Request | None = None) -> str:
    """Return best-effort client IP without trusting arbitrary spoofed headers by default."""
    active_req = req or request
    remote = active_req.remote_addr or "unknown"
    return remote[:64]


def redact_sensitive(data: Any) -> Any:
    """Recursively redact sensitive keys from dictionaries before audit logging."""
    if isinstance(data, dict):
        cleaned: dict[str, Any] = {}
        for key, value in data.items():
            if str(key).lower() in SENSITIVE_KEYS:
                cleaned[str(key)] = "[REDACTED]"
            else:
                cleaned[str(key)] = redact_sensitive(value)
        return cleaned
    if isinstance(data, (list, tuple)):
        return [redact_sensitive(item) for item in data]
    if isinstance(data, str) and len(data) > 500:
        return data[:500] + "..."
    return data


def sanitize_csv_cell(value: Any) -> str:
    """Prevent spreadsheet formula injection in exported CSV files."""
    if value is None:
        return ""
    text = str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def apply_security_headers(response: Response) -> Response:
    """Attach standard security headers to every HTTP response."""
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Permissions-Policy",
        "geolocation=(), microphone=(), camera=(), payment=()",
    )
    # Content Security Policy: self-hosted assets + inline styles for Bootstrap/Chart.js tweaks
    csp = (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; "
        "font-src 'self' data:; "
        "connect-src 'self'; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self'"
    )
    response.headers.setdefault("Content-Security-Policy", csp)
    if current_app.config.get("SESSION_COOKIE_SECURE") and not current_app.debug:
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )
    return response


def log_audit_event(
    *,
    action: str,
    entity_type: str,
    entity_id: int | str | None = None,
    summary: str = "",
    actor_id: int | None = None,
    details: dict[str, Any] | None = None,
    commit: bool = False,
) -> None:
    """Record an administrative or security event in AuditLog with automatic redaction."""
    from app.extensions import db
    from app.models.audit_log import AuditLog

    ip_addr = None
    try:
        if request:
            ip_addr = get_client_ip(request)
    except RuntimeError:
        ip_addr = None

    safe_details = redact_sensitive(details or {})
    entry = AuditLog(
        actor_id=actor_id,
        action=action[:80],
        entity_type=entity_type[:60],
        entity_id=str(entity_id)[:64] if entity_id is not None else None,
        summary=(summary or action)[:300],
        details_json=json.dumps(safe_details, ensure_ascii=False) if safe_details else None,
        ip_address=ip_addr,
    )
    db.session.add(entry)
    if commit:
        db.session.commit()


def is_rate_limited(bucket: str, key: str, max_attempts: int, window_seconds: int) -> bool:
    """Check whether a bucket+key has exceeded max_attempts within window_seconds."""
    from app.extensions import db
    from app.models.audit_log import RateLimitEvent

    cutoff = utc_now() - timedelta(seconds=window_seconds)
    count = (
        db.session.query(RateLimitEvent.id)
        .filter(
            RateLimitEvent.bucket == bucket[:50],
            RateLimitEvent.key == key[:120],
            RateLimitEvent.created_at >= cutoff,
        )
        .count()
    )
    return count >= max_attempts


def record_rate_limit_hit(bucket: str, key: str) -> None:
    """Persist a rate-limit event and occasionally prune stale records."""
    from app.extensions import db
    from app.models.audit_log import RateLimitEvent

    event = RateLimitEvent(bucket=bucket[:50], key=key[:120])
    db.session.add(event)
    # Opportunistic cleanup of events older than 24 hours
    stale_cutoff = utc_now() - timedelta(hours=24)
    db.session.query(RateLimitEvent).filter(RateLimitEvent.created_at < stale_cutoff).delete(
        synchronize_session=False
    )
    db.session.commit()


def clear_rate_limit(bucket: str, key: str) -> None:
    """Clear rate-limit events for a bucket+key after successful authentication."""
    from app.extensions import db
    from app.models.audit_log import RateLimitEvent

    db.session.query(RateLimitEvent).filter(
        RateLimitEvent.bucket == bucket[:50],
        RateLimitEvent.key == key[:120],
    ).delete(synchronize_session=False)
    db.session.commit()
