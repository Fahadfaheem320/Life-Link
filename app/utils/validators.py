"""Server-side validation helpers for LifeLink."""

from __future__ import annotations

import re
from datetime import date

from email_validator import EmailNotValidError, validate_email
from wtforms.validators import ValidationError

from app.utils.constants import BLOOD_GROUPS, PROVINCES

PHONE_RE = re.compile(r"^\+?[0-9][0-9\s\-]{7,18}[0-9]$")
EMAIL_IN_TEXT_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
CNIC_RE = re.compile(r"\b\d{5}-?\d{7}-?\d\b")
LONG_DIGITS_RE = re.compile(r"\b\d{10,}\b")
CITY_RE = re.compile(r"^[A-Za-z][A-Za-z\s\-\.'’]{1,78}[A-Za-z\.]$")


def normalize_email(email: str) -> str:
    """Trim and lowercase an email address."""
    return (email or "").strip().lower()


def validate_email_address(email: str) -> tuple[bool, str]:
    """Validate email syntax without performing DNS checks."""
    cleaned = normalize_email(email)
    if not cleaned:
        return False, "Email address is required."
    try:
        info = validate_email(cleaned, check_deliverability=False)
        return True, info.normalized.lower()
    except EmailNotValidError as exc:
        return False, str(exc)


def normalize_phone(phone: str) -> str:
    """Normalize phone formatting while preserving leading +."""
    raw = (phone or "").strip()
    if raw.startswith("+"):
        return "+" + re.sub(r"[^\d]", "", raw[1:])
    return re.sub(r"[^\d]", "", raw)


def is_valid_phone(phone: str) -> bool:
    """Validate Pakistani or international phone numbers cleanly."""
    raw = (phone or "").strip()
    if not PHONE_RE.match(raw):
        return False
    digits = re.sub(r"\D", "", raw)
    return 10 <= len(digits) <= 15


def validate_password_strength(password: str) -> list[str]:
    """Return list of password policy violations, or empty list if strong."""
    errors: list[str] = []
    if not password or len(password) < 8:
        errors.append("Password must be at least 8 characters long.")
        return errors
    if len(password) > 128:
        errors.append("Password must be 128 characters or fewer.")
    if not re.search(r"[A-Z]", password):
        errors.append("Password must contain at least one uppercase letter.")
    if not re.search(r"[a-z]", password):
        errors.append("Password must contain at least one lowercase letter.")
    if not re.search(r"\d", password):
        errors.append("Password must contain at least one digit.")
    if not re.search(r"[^A-Za-z0-9]", password):
        errors.append("Password must contain at least one special character.")
    return errors


def normalize_city(city: str) -> str:
    """Trim whitespace and normalize internal spacing for a city name."""
    return " ".join((city or "").strip().split())


def is_valid_city(city: str) -> bool:
    cleaned = normalize_city(city)
    if len(cleaned) < 2 or len(cleaned) > 80:
        return False
    return bool(CITY_RE.match(cleaned))


def is_valid_blood_group(blood_group: str) -> bool:
    return (blood_group or "").strip().upper() in BLOOD_GROUPS


def is_valid_province(province: str) -> bool:
    return (province or "").strip() in PROVINCES


def contains_sensitive_identifier(text: str) -> str | None:
    """Detect obvious email addresses, CNIC numbers, or phone numbers in public fields."""
    if not text:
        return None
    if CNIC_RE.search(text):
        return "CNIC-like national ID numbers"
    if EMAIL_IN_TEXT_RE.search(text):
        return "email addresses"
    if LONG_DIGITS_RE.search(text):
        return "phone numbers or long ID numbers"
    return None


def wtforms_password_strength(form, field) -> None:
    """WTForms validator for password strength."""
    violations = validate_password_strength(field.data or "")
    if violations:
        raise ValidationError(" ".join(violations))


def wtforms_phone(form, field) -> None:
    """WTForms validator for phone numbers."""
    if not is_valid_phone(field.data or ""):
        raise ValidationError(
            "Enter a valid phone number (10–15 digits, e.g., +92 300 1234567 or 03001234567)."
        )


def wtforms_city(form, field) -> None:
    """WTForms validator allowing custom Pakistani/international city names."""
    if not is_valid_city(field.data or ""):
        raise ValidationError("Enter a valid city name (letters, spaces, hyphens, or apostrophes).")


def wtforms_non_identifying_patient_ref(form, field) -> None:
    """Prevent sensitive personal IDs, emails, or phone numbers in patient reference."""
    found = contains_sensitive_identifier(field.data or "")
    if found:
        raise ValidationError(
            f"Do not include {found}. Use patient initials or a short non-identifying code (e.g., 'Patient A.K.' or 'Ward 4-B')."
        )


def wtforms_no_public_contact(form, field) -> None:
    """Warn/block phone numbers, emails, or CNICs in public additional notes."""
    found = contains_sensitive_identifier(field.data or "")
    if found:
        raise ValidationError(
            f"Please remove {found} from public details to protect privacy."
        )


def wtforms_required_date_not_past(form, field) -> None:
    """Ensure requested blood date is today or in the future."""
    if field.data and field.data < date.today():
        raise ValidationError("Required date cannot be in the past.")
