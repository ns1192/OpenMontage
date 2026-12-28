"""Loop 3 — the desk circuit breaker (CLAUDE.md Article IV).

A deterministic GREEN / YELLOW / ORANGE / RED state machine. ``evaluate`` is a
pure function of the ``RiskSnapshot`` **except** for one side effect: the first
RED latches the breaker in memory and writes an immutable ``LOCKED_BY_BREAKER``
file. While the latch is set or that file exists every evaluation, on every
process and after every restart, returns RED with a 0.0 size multiplier. If the
file cannot be written the decision is still RED and the in-memory latch holds
for the life of the process; the failure is recorded in the reason. There is
deliberately no ``unlock`` method. A human removes the file after review
(``rm state/LOCKED_BY_BREAKER``) and restarts the desk.

The lock path is anchored to this package (``<repo>/state/LOCKED_BY_BREAKER``),
never to the current working directory, so a restart from a systemd unit, a
cron job or a container entrypoint sees the same lock.

This file is protected by ``scripts/guard_sandbox.py``: agents may read it, not
write it. Threshold changes go through a human-reviewed PR.

Percent fields are fractions: ``-0.04`` means -4%.
"""
from __future__ import annotations

import json
import logging
import math
import numbers
import os
import stat
import time
from dataclasses import asdict, dataclass
from enum import Enum
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LOCK_FILE = REPO_ROOT / "state" / "LOCKED_BY_BREAKER"

log = logging.getLogger("regime_desk.kernel")


class DeskState(str, Enum):
    GREEN = "GREEN"
    YELLOW = "YELLOW"
    ORANGE = "ORANGE"
    RED = "RED"


@dataclass(frozen=True)
class RiskSnapshot:
    daily_pnl_pct: float            # fraction of desk equity, e.g. -0.021
    weekly_pnl_pct: float           # fraction of desk equity
    vol_percentile_60d: float       # 0..100
    slippage_ratio: float           # realized / modeled slippage
    feed_age_seconds: float         # age of the newest market-data tick
    position_desync_seconds: float  # how long internal vs exchange positions have disagreed

    def is_finite(self) -> bool:
        """True only if every field is a real, finite number (numpy scalars included).

        Booleans (Python or numpy) are rejected: a ``True`` where a measurement
        belongs is a wiring bug, not telemetry.
        """
        return all(_is_finite_real(v) for v in asdict(self).values())

    def as_floats(self) -> dict[str, float]:
        """Plain-float view for JSON logging; never raises."""
        out: dict[str, float | str] = {}
        for k, v in asdict(self).items():
            out[k] = float(v) if _is_real(v) else repr(v)
        return out


def _is_real(v: object) -> bool:
    if isinstance(v, bool):
        return False
    if type(v).__name__ == "bool_":  # numpy.bool_ without importing numpy
        return False
    return isinstance(v, numbers.Real)


def _is_finite_real(v: object) -> bool:
    return _is_real(v) and math.isfinite(float(v))


@dataclass(frozen=True)
class BreakerLimits:
    """Desk policy. Changing any value requires a human-reviewed PR."""
    # Tier 3 — RED: hard kill, flatten everything, lock.
    red_weekly_pnl_pct: float = -0.06
    red_feed_age_seconds: float = 30.0
    red_position_desync_seconds: float = 10.0
    # Tier 2 — ORANGE: no new entries, manage exits only.
    orange_daily_pnl_pct: float = -0.04
    orange_slippage_ratio: float = 2.5
    # Tier 1 — YELLOW: 50% size throttle.
    yellow_daily_pnl_pct: float = -0.02
    yellow_vol_percentile_60d: float = 90.0
    yellow_size_multiplier: float = 0.50


@dataclass(frozen=True)
class BreakerDecision:
    state: DeskState
    size_multiplier: float
    reason: str

    def __iter__(self):
        # Allows ``state, mult, reason = breaker.evaluate(snap)``.
        yield self.state
        yield self.size_multiplier
        yield self.reason


def classify(snap: RiskSnapshot, limits: BreakerLimits = BreakerLimits()) -> BreakerDecision:
    """Pure tiering logic. No filesystem. Same input -> same output, always."""
    if not snap.is_finite():
        return BreakerDecision(DeskState.RED, 0.0,
                               "Hard kill triggered: telemetry missing or non-finite")

    # Tier 3: RED — hard kill
    if snap.weekly_pnl_pct <= limits.red_weekly_pnl_pct:
        return BreakerDecision(DeskState.RED, 0.0,
                               f"Hard kill triggered: weekly PnL {snap.weekly_pnl_pct:+.2%} "
                               f"<= {limits.red_weekly_pnl_pct:+.0%}; flatten all & lock API")
    if snap.feed_age_seconds > limits.red_feed_age_seconds:
        return BreakerDecision(DeskState.RED, 0.0,
                               f"Hard kill triggered: market data stale {snap.feed_age_seconds:.0f}s "
                               f"> {limits.red_feed_age_seconds:.0f}s; flatten all & lock API")
    if snap.position_desync_seconds > limits.red_position_desync_seconds:
        return BreakerDecision(DeskState.RED, 0.0,
                               f"Hard kill triggered: position desync {snap.position_desync_seconds:.0f}s "
                               f"> {limits.red_position_desync_seconds:.0f}s; flatten all & lock API")

    # Tier 2: ORANGE — entry freeze
    if snap.daily_pnl_pct <= limits.orange_daily_pnl_pct:
        return BreakerDecision(DeskState.ORANGE, 0.0,
                               f"Entry freeze: daily PnL {snap.daily_pnl_pct:+.2%}; manage exits only")
    if snap.slippage_ratio > limits.orange_slippage_ratio:
        return BreakerDecision(DeskState.ORANGE, 0.0,
                               f"Entry freeze: slippage ratio {snap.slippage_ratio:.2f}x modeled; manage exits only")

    # Tier 1: YELLOW — throttle
    if snap.daily_pnl_pct <= limits.yellow_daily_pnl_pct:
        return BreakerDecision(DeskState.YELLOW, limits.yellow_size_multiplier,
                               f"Throttle active: daily PnL {snap.daily_pnl_pct:+.2%}; "
                               f"{limits.yellow_size_multiplier:.0%} size cap")
    if snap.vol_percentile_60d >= limits.yellow_vol_percentile_60d:
        return BreakerDecision(DeskState.YELLOW, limits.yellow_size_multiplier,
                               f"Throttle active: 60d vol percentile {snap.vol_percentile_60d:.0f}; "
                               f"{limits.yellow_size_multiplier:.0%} size cap")

    return BreakerDecision(DeskState.GREEN, 1.0, "Normal operations")


class CircuitBreaker:
    """Stateful wrapper: ``classify`` plus the persistent RED lock."""

    def __init__(self, lock_file: Path | str = DEFAULT_LOCK_FILE,
                 limits: BreakerLimits = BreakerLimits()) -> None:
        # Absolute from the moment of construction, so a later os.chdir() cannot
        # move the lock out from under a running desk.
        self.lock_file = Path(lock_file).absolute()
        self.limits = limits
        self._tripped = False  # in-memory latch; set on the first RED, never cleared

    # -- read side ----------------------------------------------------------
    def is_locked(self) -> bool:
        """Any entry at the lock path counts, even a dangling symlink."""
        return self._tripped or os.path.lexists(self.lock_file)

    def lock_payload(self) -> dict | None:
        if not self.is_locked():
            return None
        try:
            return json.loads(self.lock_file.read_text())
        except (OSError, json.JSONDecodeError):
            # A corrupt lock is still a lock.
            return {"corrupt": True}

    # -- the state machine --------------------------------------------------
    def evaluate(self, snap: RiskSnapshot) -> BreakerDecision:
        if self.is_locked():
            return BreakerDecision(
                DeskState.RED, 0.0,
                f"Manual unlock required after prior RED lock ({self.lock_file}); "
                "a human must review and delete the lock file, then restart the desk",
            )
        decision = classify(snap, self.limits)
        if decision.state is DeskState.RED:
            self._tripped = True  # latch first; the filesystem may fail us
            error = self._trip_red_lock(snap, decision.reason)
            if error:
                return BreakerDecision(
                    DeskState.RED, 0.0,
                    decision.reason + f" [LOCK WRITE FAILED: {error}; in-memory latch holds]",
                )
        return decision

    # -- lock side effect ---------------------------------------------------
    def _trip_red_lock(self, snap: RiskSnapshot, reason: str) -> str | None:
        """Create the lock exactly once, then make it read-only.

        ``O_EXCL`` guarantees we never overwrite an existing lock (two processes
        tripping at once keep the first record). ``chmod 0444`` makes the file
        immutable to ordinary writes; deleting it remains a deliberate human act.

        Returns ``None`` on success or if a real lock already exists, else a
        short description of the failure. Never raises: the caller has already
        latched RED in memory and must return that decision whatever happens here.
        """
        payload = {
            "tripped_at_unix": time.time(),
            "tripped_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "reason": reason,
            "snapshot": snap.as_floats(),
            "unlock_procedure": "Human review required. Then: rm " + str(self.lock_file),
        }
        body = json.dumps(payload, indent=2, default=str) + "\n"  # serialize BEFORE touching disk
        try:
            self.lock_file.parent.mkdir(parents=True, exist_ok=True)
            try:
                fd = os.open(self.lock_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o444)
            except FileExistsError:
                if self.lock_file.is_file():
                    return None  # a genuine lock is already there; keep the first record
                return f"lock path {self.lock_file} is occupied by a non-file entry"
            with os.fdopen(fd, "w") as fh:
                fh.write(body)
                fh.flush()
                os.fsync(fh.fileno())
            os.chmod(self.lock_file, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
            return None
        except OSError as exc:
            log.critical("RED lock could not be written to %s: %s", self.lock_file, exc)
            return f"{type(exc).__name__}: {exc}"
