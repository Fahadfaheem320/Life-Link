"""Main public pages blueprint (landing, info, legal, and health check)."""

from __future__ import annotations

from flask import Blueprint, jsonify, render_template
from sqlalchemy import text

from app.extensions import db
from app.services.analytics_service import get_public_stats
from app.services.request_service import get_active_emergency_requests
from app.services.search_service import get_city_options

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def index():
    """Landing page showing live database stats and active emergency requests."""
    stats = get_public_stats()
    emergency_requests = get_active_emergency_requests(limit=6)
    cities = get_city_options()
    return render_template(
        "main/index.html",
        stats=stats,
        emergency_requests=emergency_requests,
        cities=cities,
    )


@main_bp.route("/how-it-works")
def how_it_works():
    return render_template("main/how_it_works.html")


@main_bp.route("/about")
def about():
    stats = get_public_stats()
    return render_template("main/about.html", stats=stats)


@main_bp.route("/contact")
def contact():
    return render_template("main/contact.html")


@main_bp.route("/privacy-policy")
def privacy_policy():
    return render_template("main/privacy_policy.html")


@main_bp.route("/terms")
def terms():
    return render_template("main/terms.html")


@main_bp.route("/health")
def health():
    """Health check endpoint verifying live database connectivity."""
    try:
        db.session.execute(text("SELECT 1"))
        return jsonify({"status": "ok", "database": "connected", "app": "LifeLink"}), 200
    except Exception:
        return jsonify({"status": "error", "database": "unavailable", "app": "LifeLink"}), 503
