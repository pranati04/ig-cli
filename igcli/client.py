"""Session management, login, and error handling."""

from __future__ import annotations

import functools
import json

# Keep library logs from polluting CLI/JSON output.
import logging
import os
from pathlib import Path

import typer
from instagrapi import Client
from instagrapi.exceptions import (
    BadPassword,
    ChallengeRequired,
    ClientError,
    FeedbackRequired,
    LoginRequired,
    PleaseWaitFewMinutes,
    PrivateError,
    RateLimitError,
    ReloginAttemptExceeded,
    TwoFactorRequired,
)
from instagrapi.mixins.challenge import ChallengeChoice

from .output import err

logging.getLogger("instagrapi").setLevel(logging.CRITICAL)
logging.getLogger("private_request").setLevel(logging.CRITICAL)

CONFIG_DIR = Path(os.environ.get("IGCLI_HOME", "~/.config/igcli")).expanduser()


def profile_suffix() -> str:
    p = os.environ.get("IGCLI_PROFILE", "").strip()
    return f"_{p}" if p else ""


def SESSION_FILE() -> Path:
    return CONFIG_DIR / f"session{profile_suffix()}.json"


def META_FILE() -> Path:
    return CONFIG_DIR / f"meta{profile_suffix()}.json"


class IgClient(Client):
    """Client that prompts for challenge codes on the terminal."""

    def challenge_code_handler(self, username: str, choice: ChallengeChoice) -> str:
        label = "SMS" if choice == ChallengeChoice.SMS else "email"
        return typer.prompt(
            f"Instagram sent a verification code for {username} via {label}. Enter code"
        )


def save_session(cl: IgClient) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(CONFIG_DIR, 0o700)
    cl.dump_settings(SESSION_FILE())
    os.chmod(SESSION_FILE(), 0o600)
    meta = {"username": cl.username, "user_id": cl.user_id}
    META_FILE().write_text(json.dumps(meta, indent=2))
    os.chmod(META_FILE(), 0o600)


def session_meta() -> dict:
    if META_FILE().exists():
        return json.loads(META_FILE().read_text())
    return {}


class NotLoggedInError(Exception):
    """No usable saved session."""


def load_client() -> IgClient:
    """Return a client with the saved session restored.

    Raises NotLoggedInError instead of exiting — for non-CLI consumers
    (MCP server, tests) that handle errors themselves.
    """
    if not SESSION_FILE().exists():
        raise NotLoggedInError("Not logged in. Run `ig auth login` first.")
    cl = IgClient()
    cl.load_settings(SESSION_FILE())
    if not cl.authorization_data.get("sessionid"):
        raise NotLoggedInError("Saved session is incomplete. Run `ig auth login` again.")
    return cl


def get_client() -> IgClient:
    """load_client() for the CLI: prints the error and exits."""
    try:
        return load_client()
    except NotLoggedInError as e:
        err(str(e))
        raise typer.Exit(1)


def persist_session(cl: IgClient) -> None:
    """Refresh the stored session (rotated cookies etc.) after a command."""
    try:
        cl.dump_settings(SESSION_FILE())
        os.chmod(SESSION_FILE(), 0o600)
    except OSError:
        pass


def friendly_errors(fn):
    """Convert instagrapi exceptions into readable CLI errors."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (typer.Exit, typer.Abort, KeyboardInterrupt):
            raise
        except (LoginRequired, ReloginAttemptExceeded):
            err("Session expired or login required. Run `ig auth login`.")
        except TwoFactorRequired:
            err("Two-factor authentication failed. Run `ig auth login` again.")
        except ChallengeRequired as e:
            err(
                "Instagram requested a verification challenge it couldn't complete. "
                "Approve the login in the Instagram app, then retry. "
                f"({e})"
            )
        except BadPassword:
            err("Wrong password.")
        except FeedbackRequired as e:
            err(
                "Instagram blocked this action (anti-spam). Wait a while and slow down. "
                f"({e})"
            )
        except (RateLimitError, PleaseWaitFewMinutes):
            err("Rate limited by Instagram. Wait a few minutes and retry.")
        except PrivateError as e:
            if "out of date" in str(e):
                err(
                    f"{e}\n\n"
                    "Instagram is rejecting this app profile. Log in via a browser "
                    "sessionid instead: `ig auth login --sessionid <value>` "
                    "(DevTools → Application → Cookies → sessionid)."
                )
            else:
                err(str(e))
        except ClientError as e:
            err(f"Instagram error: {e}")
        except Exception as e:
            err(f"{type(e).__name__}: {e}")
        raise typer.Exit(1)

    return wrapper
