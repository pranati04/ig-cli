"""Error vocabulary shared by the CLI and the MCP server.

Exceptions are classified by class *name* along the MRO, so this module never
imports instagrapi (about 270 ms). That keeps `ig --help`, shell completion and
the local-only commands fast.
"""

from __future__ import annotations

from dataclasses import dataclass


class CliError(Exception):
    """An expected failure with a message that is ready to show to the user."""

    def __init__(self, message: str, code: str = "error"):
        super().__init__(message)
        self.code = code


class NotLoggedInError(CliError):
    """No usable saved session."""

    def __init__(self, message: str):
        super().__init__(message, code="auth_required")


_AUTH = {
    "LoginRequired", "ClientLoginRequired", "ReloginAttemptExceeded", "TwoFactorRequired", "BadPassword",
    "BadCredentials", "ClientUnauthorizedError",
}
_CHALLENGE = {"ChallengeError", "ChallengeRequired"}
_BLOCKED = {"FeedbackRequired", "SentryBlock", "ProxyAddressIsBlocked", "AccountSuspended"}
_RATE = {"RateLimitError", "PleaseWaitFewMinutes", "ClientThrottledError"}
_NETWORK = {
    "ClientConnectionError", "ClientRequestTimeout", "ClientIncompleteReadError", "RequestException",
    "ConnectionError", "TimeoutError",
}
_NOT_FOUND = {"NotFoundError", "ClientNotFoundError", "MediaUnavailable", "InvalidMediaId", "InvalidTargetUser"}


def _names(exc: BaseException) -> set[str]:
    return {c.__name__ for c in type(exc).__mro__}


def is_auth_error(exc: BaseException) -> bool:
    return bool(_names(exc) & (_AUTH | _CHALLENGE))


def is_rate_limited(exc: BaseException) -> bool:
    return bool(_names(exc) & _RATE)


def is_transient(exc: BaseException) -> bool:
    """A network blip that is worth retrying."""
    return bool(_names(exc) & _NETWORK)


def is_account_stop(exc: BaseException) -> bool:
    """The account itself is limited, blocked or logged out.

    Every further request would fail too and can make the block longer, so
    bulk work must stop here instead of moving on to the next target.
    """
    return bool(_names(exc) & (_AUTH | _CHALLENGE | _BLOCKED | _RATE))


def is_instagram_error(exc: BaseException) -> bool:
    return "ClientError" in _names(exc)


@dataclass(frozen=True)
class ErrorInfo:
    message: str
    code: str
    retryable: bool = False


def describe(exc: BaseException) -> ErrorInfo:
    """Turn any exception into a readable message plus a stable machine code."""
    if isinstance(exc, CliError):
        return ErrorInfo(str(exc), exc.code)
    names, text = _names(exc), str(exc)
    if names & {"LoginRequired", "ClientLoginRequired", "ReloginAttemptExceeded", "ClientUnauthorizedError"}:
        return ErrorInfo("Session expired or login required. Run `ig auth login`.", "auth_required")
    if "TwoFactorRequired" in names:
        return ErrorInfo("Two-factor authentication failed. Run `ig auth login` again.", "auth_required")
    if names & _CHALLENGE:
        return ErrorInfo(
            "Instagram requested a verification challenge it couldn't complete. "
            f"Approve the login in the Instagram app, then retry. ({text})",
            "challenge_required",
        )
    if names & {"BadPassword", "BadCredentials"}:
        return ErrorInfo("Wrong password.", "auth_required")
    if names & _BLOCKED:
        return ErrorInfo(
            f"Instagram blocked this action (anti-spam). Wait a while and slow down. ({text})", "action_blocked"
        )
    if names & _RATE:
        return ErrorInfo("Rate limited by Instagram. Wait a few minutes and retry.", "rate_limited", True)
    if "out of date" in text:
        return ErrorInfo(
            f"{text}\n\nInstagram is rejecting this app profile. Log in via a browser "
            "sessionid instead: `ig auth login --sessionid -` "
            "(DevTools → Application → Cookies → sessionid).",
            "client_outdated",
        )
    if names & _NOT_FOUND:
        return ErrorInfo(text or "Not found.", "not_found")
    if names & _NETWORK:
        return ErrorInfo(f"Network error — {type(exc).__name__}: {text}", "network", True)
    if "PrivateError" in names:
        return ErrorInfo(text or type(exc).__name__, "instagram_error")
    if "ClientError" in names:
        return ErrorInfo(f"Instagram error: {text}", "instagram_error")
    return ErrorInfo(f"{type(exc).__name__}: {text}", "error")
