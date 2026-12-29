"""Donor dashboard and profile management forms."""

from __future__ import annotations

from flask_wtf import FlaskForm
from wtforms import (
    BooleanField,
    PasswordField,
    SelectField,
    StringField,
    SubmitField,
    TextAreaField,
)
from wtforms.validators import DataRequired, Length, Optional

from app.utils.constants import (
    AVAILABILITY_AVAILABLE,
    AVAILABILITY_UNAVAILABLE,
    BLOOD_GROUPS,
    PROFILE_VISIBILITIES,
    PROVINCES,
    VISIBILITY_LABELS,
)
from app.utils.validators import wtforms_city, wtforms_no_public_contact, wtforms_phone


class DonorProfileForm(FlaskForm):
    full_name = StringField(
        "Full Name",
        validators=[DataRequired("Full name is required."), Length(min=2, max=120)],
    )
    phone = StringField(
        "Phone Number (Private)",
        validators=[DataRequired("Phone number is required."), wtforms_phone],
    )
    blood_group = SelectField(
        "Blood Group",
        choices=[(bg, bg) for bg in BLOOD_GROUPS],
        validators=[DataRequired()],
    )
    province = SelectField(
        "Province / Territory",
        choices=[(p, p) for p in PROVINCES],
        validators=[DataRequired()],
    )
    city = StringField(
        "City",
        validators=[DataRequired("City is required."), wtforms_city],
    )
    general_area = StringField(
        "General Area / Neighborhood (Optional)",
        validators=[Optional(), Length(max=100)],
    )
    availability_status = SelectField(
        "Availability Status",
        choices=[
            (AVAILABILITY_AVAILABLE, "Available to receive blood requests"),
            (AVAILABILITY_UNAVAILABLE, "Unavailable"),
        ],
        validators=[DataRequired()],
    )
    bio = TextAreaField(
        "Short Biography (Optional)",
        validators=[Optional(), Length(max=500), wtforms_no_public_contact],
    )
    profile_visibility = SelectField(
        "Profile Visibility",
        choices=[(v, VISIBILITY_LABELS[v]) for v in PROFILE_VISIBILITIES],
        validators=[DataRequired()],
    )
    contact_sharing_consent = BooleanField(
        "Allow contact sharing when I explicitly accept a blood request"
    )
    show_donation_count = BooleanField(
        "Display my confirmed donation count on my public profile"
    )
    submit = SubmitField("Save Profile Changes")


class DonorPrivacyForm(FlaskForm):
    profile_visibility = SelectField(
        "Profile Visibility",
        choices=[(v, VISIBILITY_LABELS[v]) for v in PROFILE_VISIBILITIES],
        validators=[DataRequired()],
    )
    contact_sharing_consent = BooleanField(
        "Allow contact-sharing opt-in when accepting blood requests"
    )
    show_donation_count = BooleanField(
        "Show my confirmed donation count on my public profile"
    )
    submit = SubmitField("Save Privacy Settings")


class AccountActionForm(FlaskForm):
    reason = StringField("Reason (Optional)", validators=[Optional(), Length(max=300)])
    current_password = PasswordField(
        "Confirm Your Password",
        validators=[DataRequired("Please enter your password to confirm this action.")],
    )
    submit = SubmitField("Confirm Action")


class DonorResponseForm(FlaskForm):
    action = SelectField(
        "Response",
        choices=[("accept", "Accept"), ("decline", "Decline"), ("withdraw", "Withdraw")],
        validators=[DataRequired()],
    )
    response_message = TextAreaField(
        "Optional Message to Requester",
        validators=[Optional(), Length(max=500)],
    )
    contact_sharing_authorized = BooleanField(
        "I explicitly authorize sharing my phone number and email with this requester for this request."
    )
    submit = SubmitField("Submit Response")
