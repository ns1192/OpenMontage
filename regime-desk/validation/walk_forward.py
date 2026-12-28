"""Purged walk-forward validation for sleeves (CLAUDE.md Article II).

Three gates live here, and every sleeve must clear all three before it may
enter the shadow book:

1. ``purged_walk_forward_splits`` — time-ordered folds with a **mandatory**
   embargo gap between the last training bar and the first test bar. The gap
   absorbs label look-ahead (a bar's label depends on bars after it). The
   caller must declare the sleeve's ``label_horizon_bars``; the splitter
   refuses an embargo shorter than that, and only under that check does it
   hold that no training label is computed from test-period data.
   ``embargo_bars=0`` is a ``ValueError``; there is no override.
2. ``cost_stress_test`` — re-prices out-of-sample per-trade returns with fees
   and slippage multiplied (desk default 2x) and requires positive expectancy.
3. ``sleeve_correlation_gate`` — rejects a candidate sleeve whose out-of-sample
   returns have |corr| >= 0.35 with any sleeve already in the book.

Bar-count defaults assume 4h bars on a 24/7 market (6 bars/day).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Iterator, Mapping, Sequence

import numpy as np
import pandas as pd

BARS_PER_DAY_4H = 6
DEFAULT_TRAIN_BARS = 180 * BARS_PER_DAY_4H   # 1080 — 180 days
DEFAULT_EMBARGO_BARS = 10 * BARS_PER_DAY_4H  # 60   — 10 days (2x a 5-day max hold)
DEFAULT_TEST_BARS = 45 * BARS_PER_DAY_4H     # 270  — 45 days strictly out-of-sample
DEFAULT_STEP_BARS = DEFAULT_TEST_BARS        # non-overlapping test folds

MAX_SLEEVE_CORRELATION = 0.35
DEFAULT_COST_STRESS_MULTIPLIER = 2.0


# --------------------------------------------------------------------------- #
# 1. Purged walk-forward splitter
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class WalkForwardFold:
    fold_id: int
    train_idx: np.ndarray
    embargo_idx: np.ndarray
    test_idx: np.ndarray
    train_start: pd.Timestamp
    train_end: pd.Timestamp      # inclusive: last training bar
    test_start: pd.Timestamp     # inclusive: first test bar
    test_end: pd.Timestamp       # inclusive: last test bar

    @property
    def gap_bars(self) -> int:
        """Bars strictly between the last train bar and the first test bar."""
        return int(self.test_idx[0] - self.train_idx[-1] - 1)


def _validate_timestamps(timestamps: pd.DatetimeIndex) -> None:
    if not isinstance(timestamps, pd.DatetimeIndex):
        raise TypeError("timestamps must be a pandas DatetimeIndex")
    if len(timestamps) == 0:
        raise ValueError("timestamps is empty")
    if not timestamps.is_monotonic_increasing:
        raise ValueError("timestamps must be sorted ascending")
    if timestamps.has_duplicates:
        raise ValueError("timestamps must be unique")


def purged_walk_forward_splits(
    timestamps: pd.DatetimeIndex,
    train_bars: int = DEFAULT_TRAIN_BARS,
    embargo_bars: int = DEFAULT_EMBARGO_BARS,
    test_bars: int = DEFAULT_TEST_BARS,
    step_bars: int | None = None,
    *,
    label_horizon_bars: int,
) -> Iterator[WalkForwardFold]:
    """Yield time-ordered folds ``[train][embargo][test]`` stepping forward.

    Args:
        timestamps: sorted, unique bar timestamps.
        train_bars: training window length.
        embargo_bars: **mandatory** gap (>= 1) between train and test. If the
            sleeve's labels look ``label_horizon_bars`` ahead, the embargo must
            be at least that long, otherwise the last training labels would be
            computed from test-period prices.
        test_bars: out-of-sample window length.
        step_bars: advance per fold; defaults to ``test_bars`` so test windows
            tile the series without overlap.
        label_horizon_bars: **required.** How many bars ahead the sleeve's
            labels look (e.g. its max hold). Enforces
            ``embargo_bars >= label_horizon_bars``. Must be a positive integer.

    Raises:
        ValueError: on any non-positive window, ``embargo_bars < 1``, a missing
            or non-positive label horizon, an embargo shorter than the label
            horizon, or unsorted / duplicated timestamps.
    """
    _validate_timestamps(timestamps)
    if step_bars is None:
        step_bars = test_bars
    for name, value in (("train_bars", train_bars), ("test_bars", test_bars), ("step_bars", step_bars)):
        if int(value) != value or value < 1:
            raise ValueError(f"{name} must be a positive integer, got {value!r}")
    if int(embargo_bars) != embargo_bars or embargo_bars < 1:
        raise ValueError(
            "embargo_bars must be >= 1: the desk constitution mandates a purge/embargo "
            f"gap between train and test (got {embargo_bars!r})"
        )
    if int(label_horizon_bars) != label_horizon_bars or label_horizon_bars < 1:
        raise ValueError(
            "label_horizon_bars must be a positive integer: declare how far ahead the "
            f"sleeve's labels look (got {label_horizon_bars!r})"
        )
    if embargo_bars < label_horizon_bars:
        raise ValueError(
            f"embargo_bars ({embargo_bars}) is shorter than label_horizon_bars "
            f"({label_horizon_bars}); training labels would see test-period prices"
        )

    n = len(timestamps)
    fold_id = 0
    cursor = 0
    while cursor + train_bars + embargo_bars + test_bars <= n:
        train_end = cursor + train_bars          # exclusive
        test_start = train_end + embargo_bars    # inclusive
        test_end = test_start + test_bars        # exclusive

        train_idx = np.arange(cursor, train_end)
        embargo_idx = np.arange(train_end, test_start)
        test_idx = np.arange(test_start, test_end)

        # Defensive invariant: the gap is exactly the embargo, every time.
        assert test_idx[0] - train_idx[-1] - 1 == embargo_bars
        assert len(embargo_idx) == embargo_bars

        yield WalkForwardFold(
            fold_id=fold_id,
            train_idx=train_idx,
            embargo_idx=embargo_idx,
            test_idx=test_idx,
            train_start=timestamps[cursor],
            train_end=timestamps[train_end - 1],
            test_start=timestamps[test_start],
            test_end=timestamps[test_end - 1],
        )
        fold_id += 1
        cursor += step_bars


def assert_no_leakage(folds: Sequence[WalkForwardFold], embargo_bars: int) -> None:
    """Raise AssertionError if any fold lets a training bar within ``embargo_bars`` of test.

    Used by tests and by the sleeve-engineer agent as a pre-flight check.
    """
    for f in folds:
        assert f.train_idx[-1] < f.test_idx[0], f"fold {f.fold_id}: train overlaps test"
        assert f.gap_bars == embargo_bars, (
            f"fold {f.fold_id}: gap is {f.gap_bars} bars, expected {embargo_bars}"
        )
        assert not np.intersect1d(f.train_idx, f.test_idx).size
        assert not np.intersect1d(f.train_idx, f.embargo_idx).size
        assert not np.intersect1d(f.embargo_idx, f.test_idx).size
        assert f.train_end < f.test_start


# --------------------------------------------------------------------------- #
# 2. 2x fee / slippage stress test
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class CostStressResult:
    multiplier: float
    baseline_expectancy_bps: float
    stressed_expectancy_bps: float
    stressed_hit_rate: float
    n_trades: int
    passed: bool
    reason: str


def cost_stress_test(
    gross_returns_bps: Sequence[float] | np.ndarray,
    fee_bps_per_side: float,
    slippage_bps_per_side: float,
    *,
    multiplier: float = DEFAULT_COST_STRESS_MULTIPLIER,
    min_trades: int = 30,
) -> CostStressResult:
    """Re-price out-of-sample trades with costs x ``multiplier`` (default 2x).

    ``gross_returns_bps`` are per-trade returns *before* costs, in basis points.
    Each trade pays fee + slippage on entry and on exit (two sides). A sleeve
    passes only if the stressed mean return is strictly positive and there are
    at least ``min_trades`` out-of-sample trades to judge it on. ``multiplier``
    may be raised above 2x for a harsher diagnostic but never lowered below it.
    """
    r = np.asarray(gross_returns_bps, dtype=float)
    if r.ndim != 1:
        raise ValueError("gross_returns_bps must be 1-D")
    if not np.all(np.isfinite(r)):
        raise ValueError("gross_returns_bps contains non-finite values")
    if fee_bps_per_side < 0 or slippage_bps_per_side < 0:
        raise ValueError("costs must be non-negative")
    if multiplier < DEFAULT_COST_STRESS_MULTIPLIER:
        raise ValueError(
            f"stress multiplier must be >= {DEFAULT_COST_STRESS_MULTIPLIER:g} "
            "(CLAUDE.md Article II.5); a weaker stress cannot produce a pass"
        )

    n = int(r.size)
    round_trip = 2.0 * (fee_bps_per_side + slippage_bps_per_side)
    baseline = r - round_trip
    stressed = r - multiplier * round_trip

    baseline_exp = float(baseline.mean()) if n else float("nan")
    stressed_exp = float(stressed.mean()) if n else float("nan")
    hit = float((stressed > 0).mean()) if n else float("nan")

    if n < min_trades:
        return CostStressResult(multiplier, baseline_exp, stressed_exp, hit, n, False,
                                f"only {n} out-of-sample trades (< {min_trades})")
    if not stressed_exp > 0:
        return CostStressResult(multiplier, baseline_exp, stressed_exp, hit, n, False,
                                f"expectancy {stressed_exp:.2f} bps <= 0 at {multiplier:g}x costs")
    return CostStressResult(multiplier, baseline_exp, stressed_exp, hit, n, True,
                            f"expectancy {stressed_exp:.2f} bps at {multiplier:g}x costs")


# --------------------------------------------------------------------------- #
# 3. Sleeve correlation gate
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class CorrelationGateResult:
    max_abs_correlation: float
    threshold: float
    passed: bool
    offenders: tuple[tuple[str, float], ...] = field(default_factory=tuple)
    reason: str = ""


def sleeve_correlation_gate(
    candidate_returns: pd.Series,
    book_returns: Mapping[str, pd.Series] | pd.DataFrame,
    *,
    threshold: float = MAX_SLEEVE_CORRELATION,
    min_overlap: int = 30,
) -> CorrelationGateResult:
    """Reject a candidate whose |corr| with any existing sleeve is >= ``threshold``.

    Returns are aligned on their index (bar timestamps); only overlapping
    observations count. The gate **fails** (never passes) whenever the
    correlation cannot be measured: fewer than ``min_overlap`` common
    observations, any non-finite value in the overlap, or a zero-variance
    series. We cannot certify independence we cannot measure. An empty book
    passes trivially.
    """
    if not 0 < threshold <= 1:
        raise ValueError("threshold must be in (0, 1]")
    if isinstance(book_returns, pd.DataFrame):
        book = {str(c): book_returns[c] for c in book_returns.columns}
    else:
        book = dict(book_returns)

    cand = pd.Series(candidate_returns).astype(float)
    offenders: list[tuple[str, float]] = []
    worst = 0.0
    for name, series in book.items():
        pair = pd.concat([cand, pd.Series(series).astype(float)], axis=1, join="inner")
        if len(pair) < min_overlap:
            return CorrelationGateResult(
                float("nan"), threshold, False, ((name, float("nan")),),
                f"only {len(pair)} overlapping observations with '{name}' (< {min_overlap})",
            )
        values = pair.to_numpy(dtype=float)
        if not np.isfinite(values).all():
            bad = int((~np.isfinite(values)).any(axis=1).sum())
            return CorrelationGateResult(
                float("nan"), threshold, False, ((name, float("nan")),),
                f"{bad} non-finite observation(s) in the overlap with '{name}'; "
                "clean the returns feed before gating",
            )
        if values[:, 0].std() == 0 or values[:, 1].std() == 0:
            return CorrelationGateResult(
                float("nan"), threshold, False, ((name, float("nan")),),
                f"correlation with '{name}' is undefined (zero variance over the overlap)",
            )
        corr = float(np.corrcoef(values[:, 0], values[:, 1])[0, 1])
        if not math.isfinite(corr):
            return CorrelationGateResult(
                float("nan"), threshold, False, ((name, float("nan")),),
                f"correlation with '{name}' is undefined",
            )
        worst = max(worst, abs(corr))
        if abs(corr) >= threshold:
            offenders.append((name, corr))

    if offenders:
        return CorrelationGateResult(
            worst, threshold, False, tuple(offenders),
            "candidate is >= {:.2f} correlated with: {}".format(
                threshold, ", ".join(f"{n} ({c:+.2f})" for n, c in offenders)),
        )
    return CorrelationGateResult(worst, threshold, True, (), f"max |corr| {worst:.2f} < {threshold:.2f}")
