"""Run one action over many targets, with pacing and honest partial results."""

from __future__ import annotations

import random
import time
from collections.abc import Callable, Sequence
from typing import Any

import typer

from .errors import CliError, describe, is_account_stop, is_instagram_error, is_transient
from .output import err, ok

DelayOpt = typer.Option(2.0, "--delay", help="Seconds between targets (random extra up to half of it)")


def for_each(targets: Sequence[str], action: Callable[[str], Any], done: str, delay: float) -> None:
    """Apply `action` to each target. It may return a verb that replaces `done`.

    A bad target (deleted post, unknown user) is reported and skipped. A problem
    with the account itself stops the run, and the untouched targets are listed.
    Exits 1 if anything was not done.
    """
    failed = 0
    for i, target in enumerate(targets):
        if i and delay > 0:
            time.sleep(delay + random.uniform(0, delay / 2))
        try:
            verb = action(target)
        except Exception as e:
            info = describe(e)
            if is_account_stop(e):
                rest = list(targets[i:])
                err(f"{info.message} Not done: {', '.join(rest)}", info.code, info.retryable, pending=rest)
                raise typer.Exit(1) from e
            if not (isinstance(e, CliError) or is_instagram_error(e) or is_transient(e)):
                raise
            err(f"{target}: {info.message}", info.code, info.retryable, target=target)
            failed += 1
        else:
            ok(f"{verb if isinstance(verb, str) else done} {target}", target=target)
    if failed:
        raise typer.Exit(1)
