"""Proof 2: RED trips LOCKED_BY_BREAKER and refuses GREEN on restart until the
lock file is manually removed."""
import json
import math
import os
import stat
from dataclasses import replace

import pytest

from kernel.circuit_breaker import (
    BreakerDecision, BreakerLimits, CircuitBreaker, DeskState, RiskSnapshot, classify,
)

HEALTHY = RiskSnapshot(
    daily_pnl_pct=0.004, weekly_pnl_pct=0.012, vol_percentile_60d=45.0,
    slippage_ratio=1.1, feed_age_seconds=1.2, position_desync_seconds=0.0,
)


@pytest.fixture
def lock(tmp_path):
    return tmp_path / "state" / "LOCKED_BY_BREAKER"


# --------------------------------------------------------------------------- #
# The restart proof
# --------------------------------------------------------------------------- #
def test_red_trips_lock_and_survives_restart_until_manually_removed(lock):
    desk = CircuitBreaker(lock_file=lock)
    assert desk.evaluate(HEALTHY).state is DeskState.GREEN
    assert not lock.exists()

    crash = replace(HEALTHY, weekly_pnl_pct=-0.061)
    state, mult, reason = desk.evaluate(crash)
    assert state is DeskState.RED and mult == 0.0 and "Hard kill" in reason
    assert lock.exists(), "RED must write LOCKED_BY_BREAKER"

    # "Restart": a brand-new process-level object with no memory of the trip.
    rebooted = CircuitBreaker(lock_file=lock)
    for _ in range(3):
        d = rebooted.evaluate(HEALTHY)
        assert d.state is DeskState.RED
        assert d.size_multiplier == 0.0
        assert "Manual unlock required" in d.reason
    # Nothing in the public API can clear it.
    assert not hasattr(rebooted, "unlock") and not hasattr(rebooted, "reset")

    # The human act: delete the file.
    os.remove(lock)
    assert rebooted.evaluate(HEALTHY).state is DeskState.GREEN
    assert CircuitBreaker(lock_file=lock).evaluate(HEALTHY).state is DeskState.GREEN


@pytest.mark.parametrize("field,value", [
    ("weekly_pnl_pct", -0.06),          # boundary inclusive
    ("weekly_pnl_pct", -0.20),
    ("feed_age_seconds", 30.01),
    ("feed_age_seconds", 999.0),
    ("position_desync_seconds", 10.01),
])
def test_every_red_trigger_writes_the_lock(lock, field, value):
    desk = CircuitBreaker(lock_file=lock)
    d = desk.evaluate(replace(HEALTHY, **{field: value}))
    assert d.state is DeskState.RED and d.size_multiplier == 0.0
    assert lock.exists()
    assert CircuitBreaker(lock_file=lock).evaluate(HEALTHY).state is DeskState.RED


def test_lock_file_is_immutable_and_never_overwritten(lock):
    desk = CircuitBreaker(lock_file=lock)
    desk.evaluate(replace(HEALTHY, feed_age_seconds=60.0))
    first = lock.read_text()
    payload = json.loads(first)
    assert payload["snapshot"]["feed_age_seconds"] == 60.0
    assert "tripped_at_unix" in payload and "reason" in payload and "unlock_procedure" in payload

    mode = stat.S_IMODE(os.stat(lock).st_mode)
    assert mode & stat.S_IWUSR == 0, "lock file must be read-only"
    if os.geteuid() != 0:  # root ignores mode bits; the O_EXCL path below covers it anyway
        with pytest.raises(PermissionError):
            lock.write_text("tampered")
    else:
        # Root can always write; prove the O_EXCL/O_NOFOLLOW creation path refuses to
        # replace an existing lock even for root.
        with pytest.raises(FileExistsError):
            os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL)

    # A second RED (e.g. another process) must not replace the original record.
    desk._trip_red_lock(replace(HEALTHY, weekly_pnl_pct=-0.5), "second")
    assert lock.read_text() == first
    # Locked desk never re-evaluates, so the file is untouched even by evaluate().
    desk.evaluate(replace(HEALTHY, weekly_pnl_pct=-0.5))
    assert lock.read_text() == first


def test_corrupt_lock_file_is_still_a_lock(lock):
    lock.parent.mkdir(parents=True)
    lock.write_text("not json")
    desk = CircuitBreaker(lock_file=lock)
    assert desk.evaluate(HEALTHY).state is DeskState.RED
    assert desk.lock_payload() == {"corrupt": True}
    lock.write_text("")
    assert desk.evaluate(HEALTHY).state is DeskState.RED


def test_default_lock_path_is_absolute_and_repo_anchored(monkeypatch, tmp_path):
    from kernel import circuit_breaker as cb
    default = CircuitBreaker().lock_file
    assert default.is_absolute()
    assert default.as_posix().endswith("/state/LOCKED_BY_BREAKER")
    assert default.parent.parent == cb.REPO_ROOT
    # The default does not move with the process's cwd.
    monkeypatch.chdir(tmp_path)
    assert CircuitBreaker().lock_file == default


def test_lock_survives_a_cwd_change_between_trip_and_restart(monkeypatch, tmp_path):
    a = tmp_path / "cwdA"; b = tmp_path / "cwdB"
    a.mkdir(); b.mkdir()
    monkeypatch.chdir(a)
    desk = CircuitBreaker(lock_file="state/LOCKED_BY_BREAKER")  # relative input is made absolute
    assert desk.lock_file.is_absolute()
    desk.evaluate(replace(HEALTHY, weekly_pnl_pct=-0.1))
    assert (a / "state" / "LOCKED_BY_BREAKER").exists()
    monkeypatch.chdir(b)
    assert desk.evaluate(HEALTHY).state is DeskState.RED
    assert CircuitBreaker(lock_file=a / "state" / "LOCKED_BY_BREAKER").evaluate(HEALTHY).state is DeskState.RED


def test_red_holds_in_memory_when_the_lock_cannot_be_written(tmp_path):
    # 'state' is a regular file, so the lock directory cannot be created.
    blocker = tmp_path / "state"
    blocker.write_text("not a directory")
    desk = CircuitBreaker(lock_file=blocker / "LOCKED_BY_BREAKER")
    d = desk.evaluate(replace(HEALTHY, feed_age_seconds=99.0))
    assert d.state is DeskState.RED and d.size_multiplier == 0.0
    assert "LOCK WRITE FAILED" in d.reason and "Hard kill" in d.reason
    # Same object, healthy tick: still RED. No exception escaped evaluate().
    assert desk.evaluate(HEALTHY).state is DeskState.RED
    assert desk.is_locked()


def test_red_holds_when_os_open_raises(monkeypatch, lock):
    import kernel.circuit_breaker as cb
    real_open = os.open
    def boom(*a, **k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(cb.os, "open", boom)
    desk = CircuitBreaker(lock_file=lock)
    d = desk.evaluate(replace(HEALTHY, position_desync_seconds=11.0))
    assert d.state is DeskState.RED and "No space left" in d.reason
    monkeypatch.setattr(cb.os, "open", real_open)
    assert desk.evaluate(HEALTHY).state is DeskState.RED  # latch holds


def test_dangling_symlink_at_lock_path_counts_as_locked_and_red_holds(lock):
    lock.parent.mkdir(parents=True)
    os.symlink(lock.parent / "does-not-exist", lock)
    assert not lock.exists() and os.path.lexists(lock)
    desk = CircuitBreaker(lock_file=lock)
    assert desk.is_locked()
    assert desk.evaluate(HEALTHY).state is DeskState.RED
    # And if it were planted after construction, a RED still cannot be lost.
    fresh_lock = lock.parent / "OTHER_LOCK"
    desk2 = CircuitBreaker(lock_file=fresh_lock)
    os.symlink(lock.parent / "nope", fresh_lock)
    d = desk2.evaluate(replace(HEALTHY, weekly_pnl_pct=-0.5))
    assert d.state is DeskState.RED  # the planted entry already counts as a lock
    assert desk2.evaluate(HEALTHY).state is DeskState.RED
    # The write path itself refuses to follow the symlink and reports the failure.
    err = desk2._trip_red_lock(HEALTHY, "probe")
    assert err and "non-file" in err


def test_unreadable_lock_is_still_a_lock(monkeypatch, lock):
    lock.parent.mkdir(parents=True)
    lock.write_text("{}")
    desk = CircuitBreaker(lock_file=lock)
    monkeypatch.setattr(type(lock), "read_text", lambda self, *a, **k: (_ for _ in ()).throw(PermissionError(13, "denied")))
    assert desk.evaluate(HEALTHY).state is DeskState.RED
    assert desk.lock_payload() == {"corrupt": True}


def test_numpy_scalars_are_valid_telemetry_and_json_safe(lock):
    np = pytest.importorskip("numpy")
    snap = RiskSnapshot(
        daily_pnl_pct=np.float32(0.001), weekly_pnl_pct=np.float64(0.002),
        vol_percentile_60d=np.int64(40), slippage_ratio=np.float32(1.0),
        feed_age_seconds=np.int64(1), position_desync_seconds=np.int64(0),
    )
    assert snap.is_finite()
    assert classify(snap).state is DeskState.GREEN
    for bad in (np.bool_(False), True, np.nan, np.float32("inf")):
        assert classify(replace(snap, position_desync_seconds=bad)).state is DeskState.RED
    desk = CircuitBreaker(lock_file=lock)
    d = desk.evaluate(replace(snap, feed_age_seconds=np.int64(31)))
    assert d.state is DeskState.RED and "LOCK WRITE FAILED" not in d.reason
    payload = json.loads(lock.read_text())  # numpy scalars serialized as floats
    assert payload["snapshot"]["feed_age_seconds"] == 31.0
    assert payload["snapshot"]["vol_percentile_60d"] == 40.0


# --------------------------------------------------------------------------- #
# Deterministic tiering
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("snap,expected,mult", [
    (HEALTHY, DeskState.GREEN, 1.0),
    (replace(HEALTHY, daily_pnl_pct=-0.02), DeskState.YELLOW, 0.5),
    (replace(HEALTHY, daily_pnl_pct=-0.0199), DeskState.GREEN, 1.0),
    (replace(HEALTHY, vol_percentile_60d=90.0), DeskState.YELLOW, 0.5),
    (replace(HEALTHY, vol_percentile_60d=89.9), DeskState.GREEN, 1.0),
    (replace(HEALTHY, daily_pnl_pct=-0.04), DeskState.ORANGE, 0.0),
    (replace(HEALTHY, daily_pnl_pct=-0.0399), DeskState.YELLOW, 0.5),
    (replace(HEALTHY, slippage_ratio=2.5), DeskState.GREEN, 1.0),     # strict >
    (replace(HEALTHY, slippage_ratio=2.51), DeskState.ORANGE, 0.0),
    (replace(HEALTHY, feed_age_seconds=30.0), DeskState.GREEN, 1.0),  # strict >
    (replace(HEALTHY, position_desync_seconds=10.0), DeskState.GREEN, 1.0),
    (replace(HEALTHY, weekly_pnl_pct=-0.0599), DeskState.GREEN, 1.0),
])
def test_tier_boundaries(snap, expected, mult):
    d = classify(snap)
    assert isinstance(d, BreakerDecision)
    assert d.state is expected and d.size_multiplier == mult


def test_worst_tier_wins():
    # RED conditions dominate ORANGE and YELLOW ones in the same snapshot.
    snap = replace(HEALTHY, daily_pnl_pct=-0.05, vol_percentile_60d=99.0, weekly_pnl_pct=-0.07)
    assert classify(snap).state is DeskState.RED
    snap = replace(HEALTHY, daily_pnl_pct=-0.05, vol_percentile_60d=99.0)
    assert classify(snap).state is DeskState.ORANGE
    # Good weekly PnL never rescues a bad day.
    snap = replace(HEALTHY, daily_pnl_pct=-0.045, weekly_pnl_pct=0.10)
    assert classify(snap).state is DeskState.ORANGE


def test_classify_is_pure_and_deterministic(lock):
    snap = replace(HEALTHY, daily_pnl_pct=-0.03)
    results = {classify(snap) for _ in range(50)}
    assert len(results) == 1
    assert not lock.exists()


@pytest.mark.parametrize("field", ["daily_pnl_pct", "weekly_pnl_pct", "vol_percentile_60d",
                                   "slippage_ratio", "feed_age_seconds", "position_desync_seconds"])
@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_missing_or_non_finite_telemetry_is_red(lock, field, bad):
    desk = CircuitBreaker(lock_file=lock)
    d = desk.evaluate(replace(HEALTHY, **{field: bad}))
    assert d.state is DeskState.RED and "non-finite" in d.reason
    assert lock.exists()


def test_custom_limits_are_honoured(lock):
    strict = BreakerLimits(red_weekly_pnl_pct=-0.01)
    desk = CircuitBreaker(lock_file=lock, limits=strict)
    assert desk.evaluate(replace(HEALTHY, weekly_pnl_pct=-0.011)).state is DeskState.RED
    assert lock.exists()


def test_decision_unpacks_like_the_original_tuple():
    state, mult, reason = classify(HEALTHY)
    assert (state, mult) == (DeskState.GREEN, 1.0) and isinstance(reason, str)
    assert DeskState.RED == "RED"  # str enum for JSON logging
