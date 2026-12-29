"""Blood requester forms."""

from __future__ import annotations

from datetime import date

from flask_wtf import FlaskForm
from wtforms import (
    BooleanField,
    DateField,
    IntegerField,
    PasswordField,
    SelectField,
    StringField,
    SubmitField,
    TextAreaField,
)
from wtforms.validators import DataRequired, Length, NumberRange, Optional

from app.utils.constants import BLOOD_GROUPS, PROVINCES, URGENCY_LABELS, URGENCY_LEVELS
from app.utils.validators import (
    wtforms_city,
    wtforms_no_public_contact,
    wtforms_non_identifying_patient_ref,
    wtforms_phone,
    wtforms_required_date_not_past,
)


class BloodRequestForm(FlaskForm):
    patient_reference = StringField(
        "Patient Initials or Non-Identifying Reference",
        validators=[
            DataRequired("Enter patient initials or a short code."),
            Length(min=2, max=40),
            wtforms_non_identifying_patient_ref,
        ],
    )
    blood_group = SelectField(
        "Required Blood Group",
        choices=[("", "Select blood group")] + [(bg, bg) for bg in BLOOD_GROUPS],
        validators=[DataRequired("Select the required blood group.")],
    )
    units_required = IntegerField(
        "Required Units",
        default=1,
        validators=[
            DataRequired("Enter the number of required units."),
            NumberRange(min=1, max=20, message="Units required must be between 1 and 20."),
        ],
    )
    hospital_name = StringField(
        "Hospital or Blood Bank Name",
        validators=[DataRequired("Hospital name is required."), Length(min=3, max=140)],
    )
    province = SelectField(
        "Province / Territory",
        choices=[("", "Select province")] + [(p, p) for p in PROVINCES],
        validators=[DataRequired("Select province or territory.")],
    )
    city = StringField(
        "City",
        validators=[DataRequired("City is required."), wtforms_city],
    )
    urgency_level = SelectField(
        "Urgency Level",
        choices=[(u, URGENCY_LABELS[u]) for u in URGENCY_LEVELS],
        default="normal",
        validators=[DataRequired()],
    )
    required_date = DateField(
        "Required Date",
        default=date.today,
        validators=[DataRequired("Required date is required."), wtforms_required_date_not_past],
    )
    additional_info = TextAreaField(
        "Additional Information (Optional — do not include phone, email, or CNIC)",
        validators=[Optional(), Length(max=800), wtforms_no_public_contact],
    )
    is_public = BooleanField(
        "List this request publicly (privacy-safe) and notify matching available donors",
        default=True,
    )
    submit = SubmitField("Submit Blood Request")


class ScheduleDonationForm(FlaskForm):
    donation_date = DateField(
        "Scheduled Donation Date",
        default=date.today,
        validators=[DataRequired("Select a donation date.")],
    )
    hospital_name = StringField(
        "Hospital / Blood Bank",
        validators=[DataRequired("Hospital name is required."), Length(min=3, max=140)],
    )
    city = StringField("City", validators=[Optional(), Length(max=80)])
    notes = TextAreaField("Notes (Optional)", validators=[Optional(), Length(max=400)])
    submit = SubmitField("Schedule Donation")


class RequesterProfileForm(FlaskForm):
    full_name = StringField(
        "Full Name",
        validators=[DataRequired("Full name is required."), Length(min=2, max=120)],
    )
    phone = StringField(
        "Phone Number (Private)",
        validators=[DataRequired("Phone number is required."), wtforms_phone],
    )
    submit = SubmitField("Save Contact Details")


class RequesterAccountActionForm(FlaskForm):
    reason = StringField("Reason (Optional)", validators=[Optional(), Length(max=300)])
    current_password = PasswordField(
        "Confirm Your Password",
        validators=[DataRequired("Please enter your password to confirm.")],
    )
    submit = SubmitField("Confirm Action")
