"""Authorization decorators enforcing active accounts and role boundaries."""

from __future__ import annotations

from collections.abc import Callable
from functools import wraps

from flask import abort, flash, redirect, request, url_for
from flask_login import current_user, logout_user

from app.utils.constants import ACCOUNT_ACTIVE, ROLE_ADMIN, ROLE_DONOR, ROLE_REQUESTER


def active_account_required(view: Callable) -> Callable:
    """Require an authenticated user whose account status is active."""

    @wraps(view)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated:
            return redirect(url_for("auth.login", next=request.full_path if request.query_string else request.path))
        if current_user.account_status != ACCOUNT_ACTIVE:
            logout_user()
            flash(
                "Your account is not currently active. Please contact support if you believe this is an error.",
                "danger",
            )
            return redirect(url_for("auth.login"))
        return view(*args, **kwargs)

    return wrapper


def role_required(*roles: str) -> Callable:
    """Require an active authenticated user holding one of the given roles."""

    def decorator(view: Callable) -> Callable:
        @wraps(view)
        def wrapper(*args, **kwargs):
            if not current_user.is_authenticated:
                next_url = request.full_path if request.query_string else request.path
                return redirect(url_for("auth.login", next=next_url))
            if current_user.account_status != ACCOUNT_ACTIVE:
                logout_user()
                flash(
                    "Your account is not currently active. Please contact support if you believe this is an error.",
                    "danger",
                )
                return redirect(url_for("auth.login"))
            if current_user.role not in roles:
                abort(403)
            return view(*args, **kwargs)

        return wrapper

    return decorator


def donor_required(view: Callable) -> Callable:
    return role_required(ROLE_DONOR)(view)


def requester_required(view: Callable) -> Callable:
    return role_required(ROLE_REQUESTER)(view)


def admin_required(view: Callable) -> Callable:
    return role_required(ROLE_ADMIN)(view)
