"""Password login via instagram.com's web endpoint.

When Instagram gates the mobile-app login endpoints behind a minimum app
version (error_type=needs_upgrade), the web login flow often still works —
it's the same endpoint the website itself uses. A successful login yields a
`sessionid` cookie we can hand to instagrapi's `login_by_sessionid`.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Optional

import requests

WEB_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
LOGIN_PAGE = "https://www.instagram.com/accounts/login/"
LOGIN_AJAX = "https://www.instagram.com/accounts/login/ajax/"
TWO_FACTOR_AJAX = "https://www.instagram.com/accounts/login/ajax/two_factor/"


class WebLoginError(Exception):
    """Login failed with a human-readable reason."""


class WebTwoFactorRequired(Exception):
    """2FA needed. Carries the live session + identifier to resume."""

    def __init__(self, session: requests.Session, identifier: str):
        super().__init__("Two-factor authentication required")
        self.session = session
        self.identifier = identifier


def _authenticated(session: requests.Session) -> str:
    sid = session.cookies.get("sessionid", domain=".instagram.com") or session.cookies.get(
        "sessionid"
    )
    if not sid:
        raise WebLoginError("Login reported success but no sessionid cookie was set.")
    return sid


def _fail_reason(payload: dict) -> str:
    if payload.get("message") and payload["message"] not in ("fail", ""):
        return str(payload["message"])
    if payload.get("checkpoint_url"):
        return (
            "Instagram requires a checkpoint verification. Log in at instagram.com "
            "from this machine/network and approve the prompt, then retry."
        )
    if payload.get("user") is False:
        return "Instagram rejected the username or password."
    if payload.get("spam"):
        return "Instagram flagged this login as suspicious. Try again later."
    return f"Login failed: {payload}"


def web_login(
    username: str,
    password: str,
    proxy: Optional[str] = None,
    get_code: Optional[Callable[[dict], str]] = None,
) -> str:
    """Log in via the web endpoint and return a sessionid.

    `get_code` is called with the `two_factor_info` dict when 2FA is
    required and should return the code (e.g. a typer.prompt wrapper).
    """
    session = requests.Session()
    if proxy:
        session.proxies.update({"http": proxy, "https": proxy})
    session.headers.update(
        {
            "User-Agent": WEB_UA,
            "X-Requested-With": "XMLHttpRequest",
            "Referer": LOGIN_PAGE,
        }
    )
    session.get(LOGIN_PAGE, timeout=30)
    csrf = session.cookies.get("csrftoken")
    if not csrf:
        raise WebLoginError("Could not obtain a CSRF token from instagram.com.")
    session.headers["X-CSRFToken"] = csrf

    enc_password = f"#PWD_INSTAGRAM_BROWSER:0:{int(time.time())}:{password}"
    resp = session.post(
        LOGIN_AJAX,
        data={
            "username": username,
            "enc_password": enc_password,
            "queryParams": "{}",
            "optIntoOneTap": "false",
        },
        timeout=30,
    )
    try:
        payload = resp.json()
    except ValueError:
        raise WebLoginError(f"Unexpected response (HTTP {resp.status_code}).")

    if payload.get("authenticated"):
        return _authenticated(session)

    if payload.get("two_factor_required"):
        info = payload.get("two_factor_info") or {}
        identifier = info.get("two_factor_identifier")
        if not get_code:
            raise WebTwoFactorRequired(session, identifier or "")
        return web_two_factor(session, username, identifier or "", get_code(info))

    raise WebLoginError(_fail_reason(payload))


def web_two_factor(
    session: requests.Session, username: str, identifier: str, code: str
) -> str:
    """Submit a 2FA code on an in-flight web login session."""
    resp = session.post(
        TWO_FACTOR_AJAX,
        data={
            "username": username,
            "verificationCode": code.strip().replace(" ", ""),
            "two_factor_identifier": identifier,
        },
        timeout=30,
    )
    try:
        payload = resp.json()
    except ValueError:
        raise WebLoginError(f"Unexpected 2FA response (HTTP {resp.status_code}).")
    if payload.get("authenticated"):
        return _authenticated(session)
    raise WebLoginError(_fail_reason(payload))
