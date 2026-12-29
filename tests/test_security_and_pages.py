"""Tests for public pages, CSRF enforcement, security headers, errors, and production config guards."""

from __future__ import annotations

import pytest

from app.config import ProductionConfig
from app.utils.security import sanitize_csv_cell
from tests.conftest import make_donor, make_request, make_user


def test_public_pages_and_health_endpoint(client, app):
    with app.app_context():
        req_u = make_user(email="pubreq@example.com")
        make_donor(email="pubdon@example.com", blood_group="O-", city="Peshawar")
        make_request(req_u, blood_group="O-", urgency="emergency")

    for path in ["/", "/how-it-works", "/about", "/contact", "/privacy-policy", "/terms", "/donors", "/requests"]:
        resp = client.get(path)
        assert resp.status_code == 200, f"Failed GET {path}"
        assert resp.headers.get("X-Content-Type-Options") == "nosniff"
        assert resp.headers.get("X-Frame-Options") == "DENY"
        assert "default-src 'self'" in resp.headers.get("Content-Security-Policy", "")

    health = client.get("/health")
    assert health.status_code == 200
    assert health.get_json()["database"] == "connected"


def test_csrf_protection_enforced(client):
    resp = client.post("/auth/login", data={"email": "x@example.com", "password": "y"})
    assert resp.status_code == 400


def test_custom_error_pages(client):
    r404 = client.get("/nonexistent-lifelink-page")
    assert r404.status_code == 404
    assert "Page Not Found" in r404.get_data(as_text=True)


def test_csv_formula_injection_sanitized():
    assert sanitize_csv_cell("=SUM(A1:A2)") == "'=SUM(A1:A2)"
    assert sanitize_csv_cell("+cmd") == "'+cmd"
    assert sanitize_csv_cell("Lahore") == "Lahore"


def test_production_config_rejects_weak_secret(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "dev-only-ephemeral-key-change-in-env")
    with pytest.raises(RuntimeError):
        ProductionConfig.validate()
