"""WSGI production entry point for Gunicorn (Linux) and Waitress (Windows)."""

from __future__ import annotations

import os

from dotenv import load_dotenv

load_dotenv()

from app import create_app  # noqa: E402

app = create_app(os.getenv("FLASK_ENV", "production"))
