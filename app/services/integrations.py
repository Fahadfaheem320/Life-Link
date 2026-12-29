"""Clean interfaces reserved for optional future external integrations.

External providers (Email, SMS, GPS nearby search, Hospital/Blood Bank APIs)
are intentionally NOT enabled without real credentials, permissions, and testing.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class DeliveryResult:
    """Standard result object for future notification adapters."""

    configured: bool
    delivered: bool
    provider: str
    detail: str


class NotificationChannel(ABC):
    """Interface for future email/SMS notification delivery providers."""

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True only when real provider credentials are validated."""

    @abstractmethod
    def send(self, recipient: str, subject: str, body: str) -> DeliveryResult:
        """Send a notification message through the external channel."""


class UnconfiguredEmailChannel(NotificationChannel):
    """Explicit no-op email channel that never simulates email delivery."""

    def is_configured(self) -> bool:
        return False

    def send(self, recipient: str, subject: str, body: str) -> DeliveryResult:
        return DeliveryResult(
            configured=False,
            delivered=False,
            provider="email",
            detail="Email delivery is not configured in this environment.",
        )


class UnconfiguredSMSChannel(NotificationChannel):
    """Explicit no-op SMS channel that never simulates SMS delivery."""

    def is_configured(self) -> bool:
        return False

    def send(self, recipient: str, subject: str, body: str) -> DeliveryResult:
        return DeliveryResult(
            configured=False,
            delivered=False,
            provider="sms",
            detail="SMS delivery is not configured in this environment.",
        )


class NearbySearchProvider(ABC):
    """Interface for future opt-in GPS/radius-based donor discovery."""

    @abstractmethod
    def is_enabled(self) -> bool:
        """Return True when geolocation discovery is enabled and consented."""


class HospitalVerificationProvider(ABC):
    """Interface for future hospital / licensed blood bank integration."""

    @abstractmethod
    def is_enabled(self) -> bool:
        """Return True when an authorized hospital integration is configured."""
