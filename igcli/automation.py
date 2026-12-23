"""Building blocks for DM automation: pacing, the daily cap, and polling."""

from __future__ import annotations

import contextlib
import random
import time
from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

from .errors import CliError, describe, is_account_stop, is_instagram_error, is_rate_limited, is_transient
from .output import info, warn
from .state import load_json, state_path, update_json
from .storage import file_lock

if TYPE_CHECKING:
    from .igclient import IgClient

T = TypeVar("T")
DAY = 24 * 3600


class DailyLimitReached(CliError):
    def __init__(self, limit: int, free_at: float):
        when = datetime.fromtimestamp(free_at).strftime("%Y-%m-%d %H:%M")
        super().__init__(
            f"Daily limit reached: {limit} automated DMs in 24 hours. Next slot at {when} "
            "(--daily-limit N changes it, 0 turns it off).",
            "daily_limit",
        )


class DmSender:
    """Sends automated DMs with spacing and a rolling 24-hour cap.

    The cap counts every automated DM of the profile, whichever command sent it,
    because Instagram limits the account and not the command.
    """

    def __init__(self, cl: IgClient, delay: float, jitter: float, daily_limit: int):
        self.cl, self.delay, self.jitter, self.daily_limit = cl, delay, jitter, daily_limit
        self.sent = 0
        self._last_try: float | None = None

    def check_daily_limit(self) -> None:
        if self.daily_limit <= 0:
            return
        recent = _recent(load_json(_ledger(), []))
        if len(recent) >= self.daily_limit:
            raise DailyLimitReached(self.daily_limit, recent[-self.daily_limit] + DAY)

    def send(self, prepare: Callable[[], tuple[str, dict[str, Any]]]) -> Any:
        """`prepare` returns (text, direct_send kwargs). It may call Instagram, so
        it runs after the wait."""
        self.check_daily_limit()
        self._pace()
        try:
            text, target = prepare()
            msg = self.cl.direct_send(text, **target)
        except Exception as e:
            if not is_account_stop(e):
                raise
            problem = describe(e)
            raise CliError(f"{problem.message} Stopped after {self.sent} message(s).", problem.code) from e
        self.sent += 1
        update_json(_ledger(), lambda stamps: [*_recent(stamps), time.time()], [])
        return msg

    def _pace(self) -> None:
        if self._last_try is not None:
            gap = self.delay + (random.uniform(0, self.jitter) if self.jitter else 0)
            wait = gap - (time.monotonic() - self._last_try)
            if wait > 0:
                info(f"  waiting {wait:.0f}s…")
                time.sleep(wait)
        self._last_try = time.monotonic()


def _ledger() -> Path:
    return state_path("dm_daily")


def _recent(stamps: list[float]) -> list[float]:
    cutoff = time.time() - DAY
    return [s for s in stamps if s > cutoff]


def fetch(read: Callable[[], T], poll: int) -> T:
    """Run a read request. While polling, wait out network problems and rate
    limits; a logged-out or blocked account still ends the run."""
    wait = 0
    while True:
        try:
            return read()
        except Exception as e:
            limited = is_rate_limited(e)
            retry = limited or is_transient(e) or (is_instagram_error(e) and not is_account_stop(e))
            if not poll or not retry:
                raise
            floor, ceiling = (900, 3600) if limited else (max(poll, 10), max(poll, 300))
            wait = min(max(wait * 2, floor), ceiling)
            warn(f"{describe(e).message} Retrying in {wait}s.")
            time.sleep(wait)


@contextlib.contextmanager
def single_run(log: Path, key: str = "") -> Iterator[None]:
    """Refuse a second run on the same log: both would message the same people."""
    lock = log.with_name(f"{log.stem}{'_' + key if key else ''}.lock")
    with file_lock(lock, blocking=False) as acquired:
        if not acquired:
            raise CliError(f"Another run is already using {log}.", "busy")
        yield
