"""Flask application factory for LifeLink."""

from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

from flask import Flask, jsonify, render_template, request
from flask_login import current_user
from flask_wtf.csrf import CSRFError
from sqlalchemy import event
from sqlalchemy.engine import Engine

from app.config import CONFIG_MAP, INSTANCE_DIR
from app.extensions import csrf, db, login_manager, migrate
from app.utils.constants import (
    BLOOD_GROUPS,
    EMERGENCY_DISCLAIMER,
    MEDICAL_DISCLAIMER,
    PROVINCE_CITIES,
    PROVINCES,
    ROLE_LABELS,
)
from app.utils.security import apply_security_headers


@event.listens_for(Engine, "connect")
def _set_sqlite_pragma(dbapi_connection, connection_record) -> None:
    """Enforce foreign-key constraints and WAL-friendly busy timeout on SQLite."""
    module_name = dbapi_connection.__class__.__module__
    if "sqlite3" in module_name:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()


def _configure_logging(app: Flask) -> None:
    """Configure structured application logging without leaking secrets."""
    level_name = app.config.get("LOG_LEVEL", "INFO")
    level = getattr(logging, level_name, logging.INFO)
    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    if not app.testing:
        log_dir = Path(app.root_path).parent / "logs"
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
            file_handler = RotatingFileHandler(
                log_dir / "lifelink.log",
                maxBytes=2 * 1024 * 1024,
                backupCount=3,
                encoding="utf-8",
            )
            file_handler.setFormatter(formatter)
            file_handler.setLevel(level)
            app.logger.addHandler(file_handler)
        except OSError:
            pass

    app.logger.setLevel(level)


def create_app(config_name: str | None = None) -> Flask:
    """Build and configure a LifeLink Flask application instance."""
    resolved_name = (config_name or os.getenv("FLASK_ENV") or "development").strip().lower()
    if resolved_name not in CONFIG_MAP:
        resolved_name = "development"

    config_cls = CONFIG_MAP[resolved_name]
    if resolved_name == "production" and hasattr(config_cls, "validate"):
        config_cls.validate()

    INSTANCE_DIR.mkdir(parents=True, exist_ok=True)

    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_cls)

    _configure_logging(app)

    # Ensure models are imported before Flask-Migrate inspects metadata
    from app import models  # noqa: F401
    from app.models.user import User

    db.init_app(app)
    migrate.init_app(app, db, render_as_batch=True)
    login_manager.init_app(app)
    csrf.init_app(app)

    @login_manager.user_loader
    def load_user(user_id: str) -> User | None:
        try:
            uid = int(user_id)
        except (TypeError, ValueError):
            return None
        return db.session.get(User, uid)

    # Register blueprints
    from app.blueprints.admin import admin_bp
    from app.blueprints.auth import auth_bp
    from app.blueprints.donor import donor_bp
    from app.blueprints.main import main_bp
    from app.blueprints.notifications import notifications_bp
    from app.blueprints.requester import requester_bp
    from app.blueprints.requests import requests_bp
    from app.blueprints.search import search_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp, url_prefix="/auth")
    app.register_blueprint(search_bp)
    app.register_blueprint(requests_bp)
    app.register_blueprint(donor_bp, url_prefix="/donor")
    app.register_blueprint(requester_bp, url_prefix="/requester")
    app.register_blueprint(notifications_bp, url_prefix="/notifications")
    app.register_blueprint(admin_bp, url_prefix="/admin")

    # Register CLI maintenance commands
    from app.cli import register_cli_commands

    register_cli_commands(app)

    # Global template context & filters
    from app.services.notification_service import get_recent_notifications, get_unread_count

    @app.context_processor
    def inject_globals() -> dict:
        unread_count = 0
        recent_notifications = []
        if current_user.is_authenticated:
            unread_count = get_unread_count(current_user.id)
            recent_notifications = get_recent_notifications(current_user.id, limit=5)
        return {
            "app_name": app.config.get("APP_NAME", "LifeLink"),
            "blood_groups": BLOOD_GROUPS,
            "provinces": PROVINCES,
            "province_cities": PROVINCE_CITIES,
            "role_labels": ROLE_LABELS,
            "medical_disclaimer": MEDICAL_DISCLAIMER,
            "emergency_disclaimer": EMERGENCY_DISCLAIMER,
            "support_email": app.config.get("SUPPORT_EMAIL", ""),
            "support_phone": app.config.get("SUPPORT_PHONE", ""),
            "support_hours": app.config.get("SUPPORT_HOURS", ""),
            "unread_notifications_count": unread_count,
            "recent_header_notifications": recent_notifications,
        }

    @app.template_filter("timeago")
    def timeago_filter(dt) -> str:
        if not dt:
            return "Never"
        from app.utils.security import utc_now

        now = utc_now()
        if dt.tzinfo is None:
            from datetime import timezone

            dt = dt.replace(tzinfo=timezone.utc)
        delta = now - dt
        seconds = int(delta.total_seconds())
        if seconds < 60:
            return "Just now"
        minutes = seconds // 60
        if minutes < 60:
            return f"{minutes}m ago"
        hours = minutes // 60
        if hours < 24:
            return f"{hours}h ago"
        days = hours // 24
        if days < 30:
            return f"{days}d ago"
        return dt.strftime("%b %d, %Y")

    @app.template_filter("fmt_date")
    def fmt_date_filter(d) -> str:
        if not d:
            return "—"
        return d.strftime("%b %d, %Y")

    @app.template_filter("fmt_datetime")
    def fmt_datetime_filter(dt) -> str:
        if not dt:
            return "—"
        return dt.strftime("%b %d, %Y %H:%M UTC")

    # Security headers
    @app.after_request
    def _attach_headers(response):
        return apply_security_headers(response)

    # Error handlers
    def _wants_json() -> bool:
        return (
            request.path.startswith("/health")
            or request.headers.get("X-Requested-With") == "XMLHttpRequest"
            or (
                request.accept_mimetypes.best == "application/json"
                and not request.accept_mimetypes.accept_html
            )
        )

    @app.errorhandler(CSRFError)
    def handle_csrf_error(error):
        app.logger.warning("CSRF error on %s: %s", request.path, error.description)
        if _wants_json():
            return jsonify({"error": "Invalid or missing CSRF token."}), 400
        return (
            render_template(
                "errors/400.html",
                error_detail="Your form session expired or could not be verified. Please refresh and try again.",
            ),
            400,
        )

    @app.errorhandler(400)
    def handle_400(error):
        if _wants_json():
            return jsonify({"error": "Bad request."}), 400
        return render_template("errors/400.html", error_detail=None), 400

    @app.errorhandler(403)
    def handle_403(error):
        if _wants_json():
            return jsonify({"error": "Forbidden."}), 403
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def handle_404(error):
        if _wants_json():
            return jsonify({"error": "Not found."}), 404
        return render_template("errors/404.html"), 404

    @app.errorhandler(429)
    def handle_429(error):
        if _wants_json():
            return jsonify({"error": "Too many requests."}), 429
        return render_template("errors/429.html"), 429

    @app.errorhandler(500)
    def handle_500(error):
        db.session.rollback()
        app.logger.exception("Unhandled server error on %s", request.path)
        if _wants_json():
            return jsonify({"error": "Internal server error."}), 500
        return render_template("errors/500.html"), 500

    return app
