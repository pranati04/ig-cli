"""`ig account` — profile management."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer

from ..client import friendly_errors, get_client, persist_session, read_only
from ..errors import CliError
from ..output import console, dump_json, esc, ok, want_json

app = typer.Typer(help="Your account: profile, privacy, security.", no_args_is_help=True)


@app.command()
@friendly_errors
@read_only()
def info(as_json: bool = typer.Option(False, "--json")):
    """Show your account details."""
    cl = get_client()
    acc = cl.account_info()
    persist_session(cl)
    if want_json(as_json):
        dump_json(acc)
        return
    console.print(f"[bold]@{esc(acc.username)}[/bold] — {esc(acc.full_name)}")
    console.print(f"  bio   : {acc.biography}", markup=False)
    console.print(f"  url   : {acc.external_url or '-'}", markup=False)
    console.print(f"  email : {acc.email or '-'}", markup=False)
    console.print(f"  phone : {acc.phone_number or '-'}", markup=False)


@app.command()
@friendly_errors
def edit(
    full_name: Optional[str] = typer.Option(None, "--full-name", "--name"),
    biography: Optional[str] = typer.Option(None, "--bio"),
    external_url: Optional[str] = typer.Option(None, "--url"),
    email: Optional[str] = typer.Option(None, "--email"),
    phone_number: Optional[str] = typer.Option(None, "--phone"),
    username: Optional[str] = typer.Option(None, "--username"),
):
    """Edit your profile fields."""
    data = {
        k: v
        for k, v in {
            "full_name": full_name,
            "biography": biography,
            "external_url": external_url,
            "email": email,
            "phone_number": phone_number,
            "username": username,
        }.items()
        if v is not None
    }
    if not data:
        raise CliError("Nothing to update — pass at least one option.", "usage")
    cl = get_client()
    acc = cl.account_edit(**data)
    persist_session(cl)
    ok(f"Profile updated (@{acc.username}).")


@app.command()
@friendly_errors
def picture(path: Path = typer.Argument(..., exists=True, help="New profile photo")):
    """Change your profile picture."""
    cl = get_client()
    cl.account_change_picture(path)
    persist_session(cl)
    ok("Profile picture updated.")


@app.command(name="set-private")
@friendly_errors
def set_private():
    """Make your account private."""
    cl = get_client()
    cl.account_set_private()
    persist_session(cl)
    ok("Account is now private.")


@app.command(name="set-public")
@friendly_errors
def set_public():
    """Make your account public."""
    cl = get_client()
    cl.account_set_public()
    persist_session(cl)
    ok("Account is now public.")


@app.command()
@friendly_errors
@read_only()
def security(as_json: bool = typer.Option(False, "--json")):
    """Show login activity / active sessions."""
    cl = get_client()
    data = cl.account_security_info()
    persist_session(cl)
    if want_json(as_json):
        dump_json(data)
        return
    for s in data.get("login_activity", []):
        console.print(
            f"- {s.get('location','?')} | {s.get('device','?')} | "
            f"{s.get('user_agent','?')} | session {s.get('session_id','?')}"
        )
