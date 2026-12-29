"""Authentication and account security forms."""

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
from wtforms.validators import DataRequired, Email, EqualTo, Length, Optional

from app.utils.constants import (
    AVAILABILITY_AVAILABLE,
    AVAILABILITY_UNAVAILABLE,
    BLOOD_GROUPS,
    PROVINCES,
)
from app.utils.validators import wtforms_city, wtforms_password_strength, wtforms_phone


class LoginForm(FlaskForm):
    email = StringField(
        "Email Address",
        validators=[DataRequired("Please enter your email address."), Email("Enter a valid email address."), Length(max=180)],
    )
    password = PasswordField(
        "Password",
        validators=[DataRequired("Please enter your password.")],
    )
    remember_me = BooleanField("Remember me on this device")
    submit = SubmitField("Sign In")


class DonorRegisterForm(FlaskForm):
    full_name = StringField(
        "Full Name",
        validators=[DataRequired("Full name is required."), Length(min=2, max=120)],
    )
    email = StringField(
        "Email Address",
        validators=[DataRequired("Email address is required."), Email("Enter a valid email address."), Length(max=180)],
    )
    phone = StringField(
        "Phone Number",
        validators=[DataRequired("Phone number is required."), wtforms_phone],
    )
    blood_group = SelectField(
        "Blood Group",
        choices=[("", "Select blood group")] + [(bg, bg) for bg in BLOOD_GROUPS],
        validators=[DataRequired("Please select your blood group.")],
    )
    province = SelectField(
        "Province / Territory",
        choices=[("", "Select province")] + [(p, p) for p in PROVINCES],
        validators=[DataRequired("Please select your province or territory.")],
    )
    city = StringField(
        "City",
        validators=[DataRequired("City is required."), wtforms_city],
    )
    general_area = StringField(
        "General Area (Optional)",
        validators=[Optional(), Length(max=100)],
    )
    availability_status = SelectField(
        "Current Availability",
        choices=[
            (AVAILABILITY_AVAILABLE, "Available to receive blood requests"),
            (AVAILABILITY_UNAVAILABLE, "Currently unavailable"),
        ],
        default=AVAILABILITY_AVAILABLE,
        validators=[DataRequired()],
    )
    contact_sharing_consent = BooleanField(
        "Allow me to opt in to sharing my contact details when I explicitly accept a blood request"
    )
    password = PasswordField(
        "Password",
        validators=[DataRequired("Password is required."), wtforms_password_strength],
    )
    confirm_password = PasswordField(
        "Confirm Password",
        validators=[
            DataRequired("Please confirm your password."),
            EqualTo("password", message="Passwords must match."),
        ],
    )
    accept_terms = BooleanField(
        "I agree to the Terms & Conditions and Privacy Policy and understand LifeLink does not verify medical eligibility.",
        validators=[DataRequired("You must accept the Terms & Conditions and Privacy Policy.")],
    )
    submit = SubmitField("Create Donor Account")


class RequesterRegisterForm(FlaskForm):
    full_name = StringField(
        "Full Name",
        validators=[DataRequired("Full name is required."), Length(min=2, max=120)],
    )
    email = StringField(
        "Email Address",
        validators=[DataRequired("Email address is required."), Email("Enter a valid email address."), Length(max=180)],
    )
    phone = StringField(
        "Phone Number",
        validators=[DataRequired("Phone number is required."), wtforms_phone],
    )
    password = PasswordField(
        "Password",
        validators=[DataRequired("Password is required."), wtforms_password_strength],
    )
    confirm_password = PasswordField(
        "Confirm Password",
        validators=[
            DataRequired("Please confirm your password."),
            EqualTo("password", message="Passwords must match."),
        ],
    )
    accept_terms = BooleanField(
        "I agree to the Terms & Conditions and Privacy Policy.",
        validators=[DataRequired("You must accept the Terms & Conditions and Privacy Policy.")],
    )
    submit = SubmitField("Create Requester Account")


class AccountRecoveryRequestForm(FlaskForm):
    email = StringField(
        "Registered Email Address",
        validators=[DataRequired("Email address is required."), Email("Enter a valid email address."), Length(max=180)],
    )
    note = TextAreaField(
        "Brief Verification Note (Optional)",
        validators=[Optional(), Length(max=400)],
    )
    submit = SubmitField("Submit Recovery Request")


class ResetPasswordForm(FlaskForm):
    password = PasswordField(
        "New Password",
        validators=[DataRequired("New password is required."), wtforms_password_strength],
    )
    confirm_password = PasswordField(
        "Confirm New Password",
        validators=[
            DataRequired("Please confirm your new password."),
            EqualTo("password", message="Passwords must match."),
        ],
    )
    submit = SubmitField("Reset Password")


class ChangePasswordForm(FlaskForm):
    current_password = PasswordField(
        "Current Password",
        validators=[DataRequired("Enter your current password.")],
    )
    new_password = PasswordField(
        "New Password",
        validators=[DataRequired("Enter a new password."), wtforms_password_strength],
    )
    confirm_password = PasswordField(
        "Confirm New Password",
        validators=[
            DataRequired("Please confirm your new password."),
            EqualTo("new_password", message="Passwords must match."),
        ],
    )
    submit = SubmitField("Update Password")
