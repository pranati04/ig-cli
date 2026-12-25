"""`ig auth` — login, logout, status."""

from __future__ import annotations

import contextlib
import json
import sys
from typing import Optional

import typer

from .. import client, state
from ..client import (
    META_FILE,
    SESSION_FILE,
    friendly_errors,
    get_client,
    persist_session,
    read_only,
    save_session,
    session_meta,
)
from ..errors import CliError
from ..output import console, dump_json, err_console, esc, ok, want_json, warn

app = typer.Typer(help="Authentication: login, logout, status.", no_args_is_help=True)

_2FA_KEYS = {
    "totp_two_factor_on",
    "sms_two_factor_on",
    "whatsapp_two_factor_on",
    "email_two_factor_on",
    "messenger_code_two_factor_on",
    "obfuscated_phone_number",
    "obfuscated_email",
    "two_factor_identifier",
    "verification_methods",
    "verification_method",
    "show_messenger_code_option",
    "eligible_for_trusted_device",
    "phone_verification_settings",
    "resend_sms_delay",
    "show_trusted_device_notification",
    "trusted_notification_polling_duration",
    "two_factor_trusted_notification",
}


def _deep_find(obj, keys, found=None, depth=0):
    if found is None:
        found = {}
    if depth > 8:
        return found
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in keys and k not in found:
                found[k] = v
            _deep_find(v, keys, found, depth + 1)
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            _deep_find(item, keys, found, depth + 1)
    elif isinstance(obj, str) and obj[:1] in "{[":
        with contextlib.suppress(ValueError, TypeError):
            _deep_find(json.loads(obj), keys, found, depth + 1)
    return found


def _truthy(v) -> bool:
    if isinstance(v, str):
        return v.strip().lower() in {"1", "true", "yes"}
    return bool(v)


def _two_factor_hint(info: dict) -> str:
    methods = []
    if _truthy(info.get("totp_two_factor_on")):
        methods.append("authenticator app (TOTP)")
    if _truthy(info.get("sms_two_factor_on")):
        methods.append("SMS")
    if _truthy(info.get("whatsapp_two_factor_on")):
        methods.append("WhatsApp")
    vm = info.get("verification_methods")
    if isinstance(vm, list) and vm:
        methods = methods or [str(m) for m in vm]
    obf = info.get("obfuscated_phone_number")
    if methods:
        hint = f"2FA methods on this account: {', '.join(methods)}"
        if obf:
            hint += f" (phone …{obf})"
        if "authenticator app (TOTP)" in methods:
            hint += "\n[i]No code is sent for the authenticator app — open it and enter the current 6-digit code.[/i]"
        return hint
    return ""


def _prompt_2fa(cl, hint: str, totp_seed: Optional[str]) -> str:
    if hint:
        err_console.print(hint)
    if totp_seed:
        code = cl.totp_generate_code(totp_seed)
        err_console.print("Using generated TOTP code from --totp-seed.")
        return code
    return typer.prompt(
        "Two-factor code (authenticator app, SMS, or 8-digit backup code)"
    )


def _print_2fa_diagnostics(cl, exc, info: dict) -> None:
    """Show what Instagram says about this 2FA requirement."""
    err_console.print("[dim]— 2FA diagnostics —[/dim]")
    if info:
        for k, v in sorted(info.items()):
            err_console.print(f"  [dim]{k}: {v}[/dim]")
    else:
        last = getattr(cl, "last_json", None)
        if last:
            err_console.print(f"  [dim]last_json: {json.dumps(last, default=str)[:800]}[/dim]")
    err_console.print(
        "[dim]If this shows no SMS/email method, Instagram may be waiting on "
        "in-app approval — open the Instagram app and look for a "
        "'Was this you?' prompt.[/dim]"
    )


def _bloks_2fa_context(cl, exc) -> str:
    context = getattr(exc, "two_step_verification_context", "") or ""
    if not context:
        context = cl._extract_two_step_verification_context(cl.last_json or {})
    return context


def _pick_2fa_method(info: dict, preferred: Optional[str]) -> str:
    if preferred:
        return preferred
    if _truthy(info.get("sms_two_factor_on")):
        return "sms"
    if _truthy(info.get("whatsapp_two_factor_on")):
        return "whatsapp"
    if _truthy(info.get("show_trusted_device_notification")) or _truthy(
        info.get("two_factor_trusted_notification")
    ):
        return "trusted_notification"
    if _truthy(info.get("totp_two_factor_on")):
        return "totp"
    vm = info.get("verification_methods")
    if isinstance(vm, list) and vm:
        return str(vm[0])
    return "totp"


def _manual_bloks_2fa(cl, exc, totp_seed: Optional[str], method_pref: Optional[str]) -> bool:
    """Drive the bloks 2FA steps so the code is sent BEFORE we prompt.

    instagrapi's login() only triggers the code send inside the retry that
    also verifies it — leaving the user prompted for a code that was never
    sent. Doing entrypoint → picker → select_method ourselves fires the
    send first.
    """
    context = _bloks_2fa_context(cl, exc)
    if not context:
        return False
    info = _deep_find(vars(exc), _2FA_KEYS)
    info.update(_deep_find(getattr(cl, "last_json", None) or {}, _2FA_KEYS))
    hint = _two_factor_hint(info)
    if hint:
        err_console.print(hint)
    method = _pick_2fa_method(info, method_pref)

    cl.bloks_two_step_verification_entrypoint(context)
    cl.bloks_two_step_verification_method_picker(context)
    if method == "backup_codes":
        cl.bloks_two_step_verification_enter_backup_code(context)
    elif method == "trusted_notification":
        err_console.print(
            "[i]Instagram is asking you to approve this login in the app — "
            "look for a 'Was this you?' prompt, then press Enter here.[/i]"
        )
    else:
        cl.bloks_two_step_verification_select_method(context, selected_method=method)
        if method != "totp":
            err_console.print(f"Instagram is sending the code via {method} — check your {method}…")

    if totp_seed:
        code = cl.totp_generate_code(totp_seed)
        err_console.print("Using generated TOTP code from --totp-seed.")
    else:
        code = typer.prompt(
            "Two-factor code (app code, SMS, or 8-digit backup — or press Enter if you approved in-app)",
            default="", show_default=False,
        )
    if code:
        is_backup = cl._looks_like_backup_code(code)
        if is_backup:
            code = cl._normalize_backup_code(code)
            cl.bloks_two_step_verification_enter_backup_code(context)
            challenge = "backup_codes"
        else:
            challenge = method
        result = cl.bloks_two_step_verification_verify_code(context, code, challenge=challenge)
    else:
        # in-app approval path: retry entrypoint — IG releases the flow once approved
        err_console.print("[i]Checking for in-app approval… (approve 'Was this you?' in the Instagram app)[/i]")
        result = cl.bloks_two_step_verification_entrypoint(context)
        if isinstance(result, dict) and result.get("status") != "ok":
            raise CliError("Not approved yet — run `ig auth login` again after approving in the app.", "auth_required")
    cl.bloks_apply_login_response(result)
    import time

    with contextlib.suppress(Exception):
        cl.login_flow()
    cl.last_login = time.time()
    return True


@app.command()
@friendly_errors
def login(
    username: Optional[str] = typer.Option(None, "--username", "-u", help="Instagram username"),
    password: Optional[str] = typer.Option(None, "--password", "-p", help="Password (omit to be prompted)"),
    proxy: Optional[str] = typer.Option(
        None, envvar="IGCLI_PROXY", help="Proxy URL, e.g. http://user:pass@host:port (saved for later commands)"
    ),
    sessionid: Optional[str] = typer.Option(
        None,
        "--sessionid",
        help="Import a sessionid cookie from a logged-in browser session "
        "(workaround when password login is rejected). Use '-' to paste it hidden or pipe it in.",
    ),
    app_version: Optional[str] = typer.Option(
        None, "--app-version", help="Try a different app profile, e.g. 448.0.0.0.20"
    ),
    legacy: bool = typer.Option(
        False, "--legacy", help="Use the legacy accounts/login endpoint instead of CAA"
    ),
    web: bool = typer.Option(
        False, "--web", help="Log in via instagram.com's web endpoint (bypasses app-version gate)"
    ),
    totp_seed: Optional[str] = typer.Option(
        None,
        "--totp-seed",
        envvar="IGCLI_TOTP_SEED",
        help="TOTP seed (base32) to auto-generate authenticator-app codes",
    ),
    tfa_method: Optional[str] = typer.Option(
        None,
        "--2fa-method",
        help="Force the 2FA delivery method: sms, whatsapp, totp, backup_codes",
    ),
):
    """Log in and save a reusable session. Handles 2FA and verification challenges.

    If Instagram reports your "version ... is out of date", log in at
    instagram.com in a browser, copy the `sessionid` cookie (DevTools →
    Application → Cookies) and run `ig auth login --sessionid -`.
    """
    from instagrapi.exceptions import ChallengeRequired, TwoFactorRequired

    from ..igclient import IgClient
    from ..weblogin import WebLoginError, WebTwoFactorRequired, web_login

    cl = IgClient()
    if proxy:
        cl.set_proxy(proxy)

    if sessionid == "-":
        at_terminal = sys.stdin.isatty()
        sessionid = typer.prompt("sessionid", hide_input=True, err=True) if at_terminal else sys.stdin.read()
    if sessionid is not None:
        sessionid = sessionid.strip().strip('"').strip("'")
        if len(sessionid) <= 30:
            raise CliError("That doesn't look like a sessionid (too short).", "usage")
        try:
            cl.login_by_sessionid(sessionid)
        except Exception as e:
            msg = str(e).replace(sessionid, "<redacted>")
            raise CliError(f"Sessionid login failed: {msg}", "auth_required")
        save_session(cl)
        ok(f"Logged in as @{cl.username} via sessionid — session saved to {SESSION_FILE()}")
        return

    if app_version:
        try:
            cl.set_app(app_version)
        except ValueError as e:
            raise CliError(str(e), "usage")

    username = username or typer.prompt("Username")
    password = password or typer.prompt("Password", hide_input=True)

    login_fn = cl.login_legacy if legacy else cl.login
    if not web:
        try:
            login_fn(username, password)
        except TwoFactorRequired as e:
            if _bloks_2fa_context(cl, e):
                # CAA/bloks: the code is only sent after method selection —
                # drive the steps manually so it is sent before prompting.
                _manual_bloks_2fa(cl, e, totp_seed, tfa_method)
            else:
                info = _deep_find(vars(e), _2FA_KEYS)
                info.update(_deep_find(getattr(cl, "last_json", None) or {}, _2FA_KEYS))
                _print_2fa_diagnostics(cl, e, info)
                code = _prompt_2fa(cl, _two_factor_hint(info), totp_seed)
                login_fn(username, password, verification_code=code)
        except ChallengeRequired:
            raise CliError(
                "Instagram asked for an extra verification challenge. "
                "Approve this login in the Instagram app / email and run `ig auth login` again.",
                "challenge_required",
            )
        except Exception as e:
            if "out of date" not in str(e):
                raise
            warn("App login rejected (version gate) — falling back to web login…")
            web = True

    if web:
        try:
            sid = web_login(
                username,
                password,
                proxy=proxy,
                get_code=lambda info: _prompt_2fa(
                    cl, _two_factor_hint(_deep_find(info, _2FA_KEYS)), totp_seed
                ),
            )
            cl.login_by_sessionid(sid)
        except WebTwoFactorRequired as e:
            raise CliError(f"Two-factor authentication required but could not prompt: {e}", "auth_required")
        except WebLoginError as e:
            raise CliError(
                f"{e}\n\n"
                "Web login failed. Last resort: copy the `sessionid` cookie from a "
                "logged-in browser (DevTools → Application → Cookies) and run "
                "`ig auth login --sessionid -`.",
                "auth_required",
            )

    save_session(cl)
    user = cl.user_info(cl.user_id)
    persist_session(cl)
    ok(f"Logged in as @{user.username} ({user.full_name}) — session saved to {SESSION_FILE()}")


@app.command()
@friendly_errors
def logout():
    """Remove the saved session."""
    removed = False
    for f in (SESSION_FILE(), META_FILE()):
        if f.exists():
            f.unlink()
            removed = True
    if removed:
        ok("Session removed.")
    else:
        warn("No saved session found.")


@app.command()
@friendly_errors
@read_only()
def status(as_json: bool = typer.Option(False, "--json", help="Raw JSON output")):
    """Show the logged-in account."""
    cl = get_client()
    info = cl.account_info()
    persist_session(cl)
    if want_json(as_json):
        dump_json(info)
        return
    meta = session_meta()
    console.print(f"[bold]@{info.username}[/bold] — {info.full_name}")
    console.print(f"  user id : {info.pk}")
    console.print(f"  email   : {info.email or '-'}")
    console.print(f"  phone   : {info.phone_number or '-'}")
    console.print(f"  session : {SESSION_FILE()}")
    if meta.get("username") and meta["username"] != info.username:
        warn(f"Saved username was @{meta['username']}")


@app.command(name="list")
@friendly_errors
@read_only()
def list_profiles(as_json: bool = typer.Option(False, "--json", help="Raw JSON output")):
    """List the saved accounts (use one with `ig --profile NAME`)."""
    active = client.SESSION_FILE()
    rows = []
    for path in sorted(client.CONFIG_DIR.glob("session*.json")):
        name = path.stem.removeprefix("session").removeprefix("_") or "default"
        meta = state.load_json(path.with_name(path.name.replace("session", "meta", 1)))
        rows.append({"profile": name, "username": meta.get("username") or "", "active": path == active})
    if want_json(as_json):
        dump_json(rows)
        return
    if not rows:
        console.print("No saved accounts. Run `ig auth login`.")
    for r in rows:
        console.print(f"{'*' if r['active'] else ' '} {esc(r['profile']):16} @{esc(r['username'])}")
