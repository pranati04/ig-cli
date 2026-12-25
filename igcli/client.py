"""Session files, client loading, and the error boundary for commands."""

from __future__ import annotations

import contextlib
import errno
import functools
import json

# Keep library logs from polluting CLI/JSON output.
import logging
import os
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

import typer

from . import output
from .errors import CliError, NotLoggedInError, describe
from .storage import write_json

if TYPE_CHECKING:
    from .igclient import IgClient

logging.getLogger("instagrapi").setLevel(logging.CRITICAL)
logging.getLogger("private_request").setLevel(logging.CRITICAL)

CONFIG_DIR = Path(os.environ.get("IGCLI_HOME", "~/.config/igcli")).expanduser()

# Set by `ig --read-only` / IGCLI_READ_ONLY=1: refuse every command that changes something.
READ_ONLY = False


def profile_suffix() -> str:
    p = os.environ.get("IGCLI_PROFILE", "").strip()
    if any(c in p for c in "/\\\0") or p.startswith("."):
        raise CliError(f"Invalid profile name {p!r} — it cannot contain slashes or start with a dot.", "usage")
    return f"_{p}" if p else ""


def SESSION_FILE() -> Path:
    return CONFIG_DIR / f"session{profile_suffix()}.json"


def META_FILE() -> Path:
    return CONFIG_DIR / f"meta{profile_suffix()}.json"


def save_session(cl: IgClient) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(CONFIG_DIR, 0o700)
    write_json(SESSION_FILE(), cl.get_settings())
    meta = {"username": cl.username, "user_id": cl.user_id}
    # instagrapi does not save the proxy. Without it, later commands would leave
    # from another IP address than the login did.
    if cl.proxy:
        meta["proxy"] = cl.proxy
    write_json(META_FILE(), meta)


def session_meta() -> dict:
    if META_FILE().exists():
        return json.loads(META_FILE().read_text())
    return {}


def load_client() -> IgClient:
    """Return a client with the saved session restored.

    Raises NotLoggedInError instead of exiting — for non-CLI consumers
    (MCP server, tests) that handle errors themselves.
    """
    if not SESSION_FILE().exists():
        raise NotLoggedInError("Not logged in. Run `ig auth login` first.")
    from .igclient import IgClient

    cl = IgClient()
    proxy = os.environ.get("IGCLI_PROXY") or session_meta().get("proxy")
    if proxy:
        cl.set_proxy(proxy)
    cl.load_settings(SESSION_FILE())
    if not cl.authorization_data.get("sessionid"):
        raise NotLoggedInError("Saved session is incomplete. Run `ig auth login` again.")
    return cl


def get_client() -> IgClient:
    """load_client() for CLI commands; friendly_errors reports a missing login."""
    return load_client()


def persist_session(cl: IgClient) -> None:
    """Refresh the stored session (rotated cookies etc.) after a command."""
    with contextlib.suppress(OSError):
        write_json(SESSION_FILE(), cl.get_settings())


def read_only(deny: tuple[str, ...] = (), force: dict[str, Any] | None = None) -> Callable:
    """Mark a command as safe in read-only mode. Commands without this mark are
    refused there, so a new command is blocked until someone classifies it.

    deny:  options that make this command change something; refused when used.
    force: option values that read-only mode overrides.
    """

    def mark(fn):
        fn.igcli_read_only = {"deny": deny, "force": force or {}}
        return fn

    return mark


def _enforce_read_only(fn: Callable, kwargs: dict) -> dict:
    rule = getattr(fn, "igcli_read_only", None)
    if rule is None:
        raise CliError("This command changes something, and read-only mode is on.", "read_only")
    used = [name for name in rule["deny"] if kwargs.get(name)]
    if used:
        raise CliError(f"Not allowed in read-only mode: {', '.join(used)}.", "read_only")
    return {**kwargs, **rule["force"]}


def friendly_errors(fn):
    """The error boundary around every command: a readable message (or a JSON
    error object) and exit code 1, never a traceback."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            if kwargs.get("as_json"):
                output.want_json(True)  # so that early failures are JSON as well
            if READ_ONLY:
                kwargs = _enforce_read_only(fn, kwargs)
            return fn(*args, **kwargs)
        except (typer.Exit, typer.Abort):
            raise
        except Exception as e:
            if isinstance(e, OSError) and e.errno == errno.EPIPE:
                raise  # `ig … | head` closed the pipe; Typer exits quietly
            info = describe(e)
            output.err(info.message, code=info.code, retryable=info.retryable)
        raise typer.Exit(1)

    return wrapper
