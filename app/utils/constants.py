"""Application constants and domain vocabularies for LifeLink."""

from __future__ import annotations

BLOOD_GROUPS: tuple[str, ...] = ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-")

# User roles
ROLE_DONOR = "donor"
ROLE_REQUESTER = "requester"
ROLE_ADMIN = "admin"
USER_ROLES: tuple[str, ...] = (ROLE_DONOR, ROLE_REQUESTER, ROLE_ADMIN)
PUBLIC_REGISTRATION_ROLES: tuple[str, ...] = (ROLE_DONOR, ROLE_REQUESTER)

ROLE_LABELS: dict[str, str] = {
    ROLE_DONOR: "Blood Donor",
    ROLE_REQUESTER: "Blood Requester",
    ROLE_ADMIN: "Administrator",
}

# Account statuses
ACCOUNT_ACTIVE = "active"
ACCOUNT_SUSPENDED = "suspended"
ACCOUNT_DEACTIVATED = "deactivated"
ACCOUNT_DELETION_REQUESTED = "deletion_requested"
ACCOUNT_STATUSES: tuple[str, ...] = (
    ACCOUNT_ACTIVE,
    ACCOUNT_SUSPENDED,
    ACCOUNT_DEACTIVATED,
    ACCOUNT_DELETION_REQUESTED,
)

ACCOUNT_STATUS_LABELS: dict[str, str] = {
    ACCOUNT_ACTIVE: "Active",
    ACCOUNT_SUSPENDED: "Suspended",
    ACCOUNT_DEACTIVATED: "Deactivated",
    ACCOUNT_DELETION_REQUESTED: "Deletion Requested",
}

# Donor availability & visibility
AVAILABILITY_AVAILABLE = "available"
AVAILABILITY_UNAVAILABLE = "unavailable"
AVAILABILITY_STATUSES: tuple[str, ...] = (AVAILABILITY_AVAILABLE, AVAILABILITY_UNAVAILABLE)

VISIBILITY_PUBLIC = "public"
VISIBILITY_REGISTERED = "registered_only"
VISIBILITY_HIDDEN = "hidden"
PROFILE_VISIBILITIES: tuple[str, ...] = (
    VISIBILITY_PUBLIC,
    VISIBILITY_REGISTERED,
    VISIBILITY_HIDDEN,
)

VISIBILITY_LABELS: dict[str, str] = {
    VISIBILITY_PUBLIC: "Public (visible to all visitors)",
    VISIBILITY_REGISTERED: "Registered users only",
    VISIBILITY_HIDDEN: "Hidden from search",
}

# Blood request urgency levels
URGENCY_NORMAL = "normal"
URGENCY_URGENT = "urgent"
URGENCY_EMERGENCY = "emergency"
URGENCY_LEVELS: tuple[str, ...] = (URGENCY_NORMAL, URGENCY_URGENT, URGENCY_EMERGENCY)

URGENCY_LABELS: dict[str, str] = {
    URGENCY_NORMAL: "Normal",
    URGENCY_URGENT: "Urgent",
    URGENCY_EMERGENCY: "Emergency",
}

# Blood request statuses & allowed transitions
REQUEST_PENDING = "pending"
REQUEST_IN_PROGRESS = "in_progress"
REQUEST_FULFILLED = "fulfilled"
REQUEST_CANCELLED = "cancelled"
REQUEST_EXPIRED = "expired"
REQUEST_STATUSES: tuple[str, ...] = (
    REQUEST_PENDING,
    REQUEST_IN_PROGRESS,
    REQUEST_FULFILLED,
    REQUEST_CANCELLED,
    REQUEST_EXPIRED,
)
ACTIVE_REQUEST_STATUSES: tuple[str, ...] = (REQUEST_PENDING, REQUEST_IN_PROGRESS)

REQUEST_STATUS_LABELS: dict[str, str] = {
    REQUEST_PENDING: "Pending",
    REQUEST_IN_PROGRESS: "In Progress",
    REQUEST_FULFILLED: "Fulfilled",
    REQUEST_CANCELLED: "Cancelled",
    REQUEST_EXPIRED: "Expired",
}

VALID_REQUEST_TRANSITIONS: dict[str, set[str]] = {
    REQUEST_PENDING: {REQUEST_IN_PROGRESS, REQUEST_FULFILLED, REQUEST_CANCELLED, REQUEST_EXPIRED},
    REQUEST_IN_PROGRESS: {REQUEST_PENDING, REQUEST_FULFILLED, REQUEST_CANCELLED, REQUEST_EXPIRED},
    REQUEST_FULFILLED: set(),
    REQUEST_CANCELLED: set(),
    REQUEST_EXPIRED: set(),
}

# Donor response statuses & allowed transitions
RESPONSE_PENDING = "pending"
RESPONSE_ACCEPTED = "accepted"
RESPONSE_DECLINED = "declined"
RESPONSE_WITHDRAWN = "withdrawn"
RESPONSE_STATUSES: tuple[str, ...] = (
    RESPONSE_PENDING,
    RESPONSE_ACCEPTED,
    RESPONSE_DECLINED,
    RESPONSE_WITHDRAWN,
)

RESPONSE_STATUS_LABELS: dict[str, str] = {
    RESPONSE_PENDING: "Pending",
    RESPONSE_ACCEPTED: "Accepted",
    RESPONSE_DECLINED: "Declined",
    RESPONSE_WITHDRAWN: "Withdrawn",
}

# Donation statuses
DONATION_SCHEDULED = "scheduled"
DONATION_COMPLETED = "completed"
DONATION_CANCELLED = "cancelled"
DONATION_STATUSES: tuple[str, ...] = (
    DONATION_SCHEDULED,
    DONATION_COMPLETED,
    DONATION_CANCELLED,
)

DONATION_STATUS_LABELS: dict[str, str] = {
    DONATION_SCHEDULED: "Scheduled",
    DONATION_COMPLETED: "Completed",
    DONATION_CANCELLED: "Cancelled",
}

# Report categories & statuses
REPORT_SUSPICIOUS_ACCOUNT = "suspicious_account"
REPORT_MISLEADING_REQUEST = "misleading_request"
REPORT_SPAM = "spam"
REPORT_HARASSMENT = "harassment"
REPORT_INAPPROPRIATE = "inappropriate_content"
REPORT_CATEGORIES: tuple[str, ...] = (
    REPORT_SUSPICIOUS_ACCOUNT,
    REPORT_MISLEADING_REQUEST,
    REPORT_SPAM,
    REPORT_HARASSMENT,
    REPORT_INAPPROPRIATE,
)

REPORT_CATEGORY_LABELS: dict[str, str] = {
    REPORT_SUSPICIOUS_ACCOUNT: "Suspicious Account",
    REPORT_MISLEADING_REQUEST: "Misleading Blood Request",
    REPORT_SPAM: "Spam",
    REPORT_HARASSMENT: "Harassment",
    REPORT_INAPPROPRIATE: "Inappropriate Content",
}

REPORT_PENDING = "pending"
REPORT_INVESTIGATING = "investigating"
REPORT_RESOLVED = "resolved"
REPORT_DISMISSED = "dismissed"
REPORT_STATUSES: tuple[str, ...] = (
    REPORT_PENDING,
    REPORT_INVESTIGATING,
    REPORT_RESOLVED,
    REPORT_DISMISSED,
)

REPORT_STATUS_LABELS: dict[str, str] = {
    REPORT_PENDING: "Pending",
    REPORT_INVESTIGATING: "Investigating",
    REPORT_RESOLVED: "Resolved",
    REPORT_DISMISSED: "Dismissed",
}

# Notification types
NOTIF_NEW_REQUEST = "new_request"
NOTIF_DIRECT_REQUEST = "direct_request"
NOTIF_REQUEST_ACCEPTED = "request_accepted"
NOTIF_REQUEST_DECLINED = "request_declined"
NOTIF_REQUEST_WITHDRAWN = "request_withdrawn"
NOTIF_REQUEST_CANCELLED = "request_cancelled"
NOTIF_REQUEST_EXPIRED = "request_expired"
NOTIF_REQUEST_FULFILLED = "request_fulfilled"
NOTIF_DONATION_SCHEDULED = "donation_scheduled"
NOTIF_DONATION_CONFIRMED = "donation_confirmed"
NOTIF_DONATION_CANCELLED = "donation_cancelled"
NOTIF_ACCOUNT_UPDATE = "account_update"
NOTIF_ADMIN_ACTION = "admin_action"

# Configurable Pakistani provinces/territories and suggested cities
# Registration is NOT restricted to this list — custom city names are accepted.
PROVINCES: tuple[str, ...] = (
    "Khyber Pakhtunkhwa",
    "Punjab",
    "Sindh",
    "Balochistan",
    "Islamabad Capital Territory",
    "Gilgit-Baltistan",
    "Azad Jammu and Kashmir",
)

PROVINCE_CITIES: dict[str, tuple[str, ...]] = {
    "Khyber Pakhtunkhwa": (
        "Peshawar",
        "Charsadda",
        "Mardan",
        "Abbottabad",
        "Swat",
        "Nowshera",
        "Kohat",
        "Dera Ismail Khan",
        "Bannu",
        "Mansehra",
        "Haripur",
    ),
    "Punjab": (
        "Lahore",
        "Rawalpindi",
        "Faisalabad",
        "Multan",
        "Gujranwala",
        "Sialkot",
        "Bahawalpur",
        "Sargodha",
        "Sahiwal",
        "Gujrat",
    ),
    "Sindh": (
        "Karachi",
        "Hyderabad",
        "Sukkur",
        "Larkana",
        "Nawabshah",
        "Mirpurkhas",
    ),
    "Balochistan": (
        "Quetta",
        "Gwadar",
        "Turbat",
        "Khuzdar",
        "Sibi",
    ),
    "Islamabad Capital Territory": ("Islamabad",),
    "Gilgit-Baltistan": ("Gilgit", "Skardu", "Hunza"),
    "Azad Jammu and Kashmir": ("Muzaffarabad", "Mirpur", "Rawalakot"),
}

ALL_SUGGESTED_CITIES: tuple[str, ...] = tuple(
    sorted({city for cities in PROVINCE_CITIES.values() for city in cities})
)

MEDICAL_DISCLAIMER = (
    "Donor availability shown on LifeLink is self-reported and does not guarantee "
    "medical eligibility or blood compatibility. All donor screening, infectious-disease "
    "testing, and cross-matching must be performed by qualified medical professionals at "
    "a licensed hospital or blood bank."
)

EMERGENCY_DISCLAIMER = (
    "In a life-threatening emergency, contact the treating hospital, licensed blood bank, "
    "or local emergency services (e.g., Rescue 1122) immediately. Do not rely solely on "
    "LifeLink."
)
