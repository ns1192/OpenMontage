"""Proof 1: no training bar ever leaks across the embargo gap into a test fold."""
import numpy as np
import pandas as pd
import pytest

from validation.walk_forward import (
    DEFAULT_EMBARGO_BARS, DEFAULT_TEST_BARS, DEFAULT_TRAIN_BARS,
    CostStressResult, assert_no_leakage, cost_stress_test,
    purged_walk_forward_splits, sleeve_correlation_gate,
)


def bars(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2024-01-01", periods=n, freq="4h", tz="UTC")


# --------------------------------------------------------------------------- #
# Leakage proofs
# --------------------------------------------------------------------------- #
def test_default_folds_have_exact_embargo_gap_and_no_overlap():
    ts = bars(4000)
    folds = list(purged_walk_forward_splits(ts, label_horizon_bars=1))
    assert len(folds) >= 5
    assert_no_leakage(folds, DEFAULT_EMBARGO_BARS)
    for f in folds:
        assert len(f.train_idx) == DEFAULT_TRAIN_BARS
        assert len(f.test_idx) == DEFAULT_TEST_BARS
        assert len(f.embargo_idx) == DEFAULT_EMBARGO_BARS


@pytest.mark.parametrize("seed", range(40))
def test_random_configs_never_leak(seed):
    rng = np.random.default_rng(seed)
    train = int(rng.integers(5, 400))
    embargo = int(rng.integers(1, 80))
    test = int(rng.integers(1, 200))
    step = int(rng.integers(1, 300))
    n = int(rng.integers(train + embargo + test, 3000))
    ts = bars(n)
    folds = list(purged_walk_forward_splits(ts, train, embargo, test, step, label_horizon_bars=1))
    assert folds, "config should produce at least one fold"
    assert_no_leakage(folds, embargo)
    for f in folds:
        # Every training bar is at least `embargo + 1` bars before every test bar.
        assert (f.test_idx.min() - f.train_idx.max()) == embargo + 1
        assert f.train_idx.max() + embargo < f.test_idx.min()
        # Timestamps agree with indices.
        assert ts[f.train_idx].max() < ts[f.embargo_idx].min() <= ts[f.embargo_idx].max() < ts[f.test_idx].min()
        assert f.train_end == ts[f.train_idx[-1]]
        assert f.test_start == ts[f.test_idx[0]]
        assert f.test_end == ts[f.test_idx[-1]]
        # Nothing runs off the end of the series.
        assert f.test_idx.max() < n


def test_label_horizon_cannot_reach_test_period():
    """A label at train bar i depends on bars (i, i + h]. With h <= embargo, the
    furthest bar any training label can see is strictly before test_start."""
    ts = bars(2500)
    embargo = 60
    horizon = 30  # 5-day max hold -> embargo is 2x
    folds = list(purged_walk_forward_splits(ts, 1080, embargo, 270, label_horizon_bars=horizon))
    for f in folds:
        last_label_bar_seen = f.train_idx.max() + horizon
        assert last_label_bar_seen < f.test_idx.min()
    # Even at horizon == embargo the label stops one bar short of the test window.
    folds = list(purged_walk_forward_splits(ts, 1080, embargo, 270, label_horizon_bars=embargo))
    for f in folds:
        assert f.train_idx.max() + embargo < f.test_idx.min()


def test_embargo_longer_than_label_horizon_is_enforced():
    with pytest.raises(ValueError, match="shorter than label_horizon"):
        list(purged_walk_forward_splits(bars(2000), 500, 10, 100, label_horizon_bars=11))


def test_label_horizon_is_mandatory_and_positive():
    with pytest.raises(TypeError):
        list(purged_walk_forward_splits(bars(2000), 500, 10, 100))  # type: ignore[call-arg]
    for bad in (0, -5, 1.5):
        with pytest.raises(ValueError, match="label_horizon_bars"):
            list(purged_walk_forward_splits(bars(2000), 500, 10, 100, label_horizon_bars=bad))


def test_test_windows_tile_without_overlap_at_default_step():
    ts = bars(5000)
    folds = list(purged_walk_forward_splits(ts, label_horizon_bars=1))
    for a, b in zip(folds, folds[1:]):
        assert a.test_idx.max() < b.test_idx.min()
        assert b.test_idx.min() - a.test_idx.max() == 1  # contiguous
        assert b.fold_id == a.fold_id + 1


def test_every_test_bar_is_out_of_sample_for_its_own_fold_only():
    """Across the whole walk, a bar used as test in fold k may later be training
    in fold k+j (that is walk-forward), but never training in the same fold."""
    ts = bars(3000)
    folds = list(purged_walk_forward_splits(ts, 300, 20, 100, 100, label_horizon_bars=1))
    for f in folds:
        assert set(f.train_idx).isdisjoint(f.test_idx)
        assert set(f.embargo_idx).isdisjoint(f.test_idx)
        assert set(f.embargo_idx).isdisjoint(f.train_idx)


# --------------------------------------------------------------------------- #
# The embargo is mandatory
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("bad", [0, -1, -60])
def test_zero_or_negative_embargo_is_rejected(bad):
    with pytest.raises(ValueError, match="embargo_bars must be >= 1"):
        list(purged_walk_forward_splits(bars(2000), 500, bad, 100, label_horizon_bars=1))


def test_fractional_embargo_is_rejected():
    with pytest.raises(ValueError):
        list(purged_walk_forward_splits(bars(2000), 500, 1.5, 100, label_horizon_bars=1))


@pytest.mark.parametrize("kw", [{"train_bars": 0}, {"test_bars": 0}, {"step_bars": 0}, {"train_bars": -5}])
def test_non_positive_windows_are_rejected(kw):
    args = dict(train_bars=100, embargo_bars=5, test_bars=50, step_bars=50)
    args.update(kw)
    with pytest.raises(ValueError):
        list(purged_walk_forward_splits(bars(1000), **args, label_horizon_bars=1))


def test_unsorted_or_duplicate_timestamps_are_rejected():
    ts = bars(500)
    with pytest.raises(ValueError, match="sorted"):
        list(purged_walk_forward_splits(ts[::-1], 100, 5, 50, label_horizon_bars=1))
    dup = ts.append(ts[-1:])
    with pytest.raises(ValueError, match="unique"):
        list(purged_walk_forward_splits(dup, 100, 5, 50, label_horizon_bars=1))
    with pytest.raises(ValueError, match="empty"):
        list(purged_walk_forward_splits(bars(0), 100, 5, 50, label_horizon_bars=1))
    with pytest.raises(TypeError):
        list(purged_walk_forward_splits(np.arange(500), 100, 5, 50, label_horizon_bars=1))


def test_too_short_series_yields_no_folds_rather_than_a_truncated_one():
    ts = bars(DEFAULT_TRAIN_BARS + DEFAULT_EMBARGO_BARS + DEFAULT_TEST_BARS - 1)
    assert list(purged_walk_forward_splits(ts, label_horizon_bars=1)) == []
    ts = bars(DEFAULT_TRAIN_BARS + DEFAULT_EMBARGO_BARS + DEFAULT_TEST_BARS)
    assert len(list(purged_walk_forward_splits(ts, label_horizon_bars=1))) == 1


def test_assert_no_leakage_catches_a_doctored_fold():
    ts = bars(2000)
    f = list(purged_walk_forward_splits(ts, 1080, 60, 270, label_horizon_bars=1))[0]
    from dataclasses import replace
    leaky = replace(f, train_idx=np.arange(0, 1081))  # one bar into the embargo
    with pytest.raises(AssertionError):
        assert_no_leakage([leaky], 60)


# --------------------------------------------------------------------------- #
# 2x cost stress test
# --------------------------------------------------------------------------- #
def test_stress_test_passes_robust_edge_and_fails_thin_edge():
    rng = np.random.default_rng(0)
    robust = rng.normal(loc=30.0, scale=20.0, size=500)   # 30 bps gross edge
    thin = rng.normal(loc=12.0, scale=20.0, size=500)     # 12 bps gross edge
    # fee 2 bps/side + slippage 2 bps/side = 8 bps round trip; 2x = 16 bps.
    ok = cost_stress_test(robust, fee_bps_per_side=2.0, slippage_bps_per_side=2.0)
    assert isinstance(ok, CostStressResult) and ok.passed and ok.multiplier == 2.0
    assert ok.stressed_expectancy_bps < ok.baseline_expectancy_bps
    bad = cost_stress_test(thin, fee_bps_per_side=2.0, slippage_bps_per_side=2.0)
    assert not bad.passed
    assert bad.baseline_expectancy_bps > 0 > bad.stressed_expectancy_bps  # survives 1x, dies at 2x


def test_stress_test_requires_enough_trades_and_rejects_bad_inputs():
    assert not cost_stress_test([50.0] * 10, 1.0, 1.0).passed
    with pytest.raises(ValueError):
        cost_stress_test([1.0, np.nan], 1.0, 1.0)
    with pytest.raises(ValueError, match="multiplier"):
        cost_stress_test([1.0] * 50, 1.0, 1.0, multiplier=0.5)
    with pytest.raises(ValueError, match="Article II.5"):
        cost_stress_test([50.0] * 50, 1.0, 1.0, multiplier=1.0)  # no weaker-than-2x pass
    assert cost_stress_test([50.0] * 50, 1.0, 1.0, multiplier=3.0).passed
    with pytest.raises(ValueError):
        cost_stress_test([1.0] * 50, -1.0, 1.0)


# --------------------------------------------------------------------------- #
# Correlation gate
# --------------------------------------------------------------------------- #
def test_correlation_gate_blocks_correlated_candidate_and_passes_independent_one():
    rng = np.random.default_rng(1)
    idx = bars(600)
    base = pd.Series(rng.normal(size=600), index=idx)
    book = {"trend": base, "carry": pd.Series(rng.normal(size=600), index=idx)}
    clone = base * 0.7 + pd.Series(rng.normal(size=600), index=idx) * 0.3
    res = sleeve_correlation_gate(clone, book)
    assert not res.passed and res.offenders[0][0] == "trend" and res.max_abs_correlation >= 0.35
    indep = pd.Series(rng.normal(size=600), index=idx)
    res = sleeve_correlation_gate(indep, book)
    assert res.passed and res.max_abs_correlation < 0.35
    assert sleeve_correlation_gate(indep, {}).passed


def test_correlation_gate_is_two_sided_and_needs_overlap():
    rng = np.random.default_rng(2)
    idx = bars(300)
    base = pd.Series(rng.normal(size=300), index=idx)
    assert not sleeve_correlation_gate(-base, {"a": base}).passed  # -1.0 corr
    short = pd.Series(rng.normal(size=10), index=idx[:10])
    res = sleeve_correlation_gate(short, {"a": base})
    assert not res.passed and "overlapping" in res.reason
    df = pd.DataFrame({"a": base, "b": rng.normal(size=300)}, index=idx)
    assert sleeve_correlation_gate(pd.Series(rng.normal(size=300), index=idx), df).passed


def test_correlation_gate_fails_closed_on_non_finite_or_flat_series():
    rng = np.random.default_rng(3)
    idx = bars(300)
    base = pd.Series(rng.normal(size=300), index=idx)
    clone = base.copy(); clone.iloc[5] = np.inf
    res = sleeve_correlation_gate(clone, {"trend": base})
    assert not res.passed and "non-finite" in res.reason
    poisoned_book = base.copy(); poisoned_book.iloc[7] = -np.inf
    assert not sleeve_correlation_gate(pd.Series(rng.normal(size=300), index=idx), {"trend": poisoned_book}).passed
    nan_clone = base.copy(); nan_clone.iloc[9] = np.nan
    assert not sleeve_correlation_gate(nan_clone, {"trend": base}).passed
    flat = pd.Series(0.0, index=idx)
    res = sleeve_correlation_gate(base, {"flat": flat})
    assert not res.passed and "zero variance" in res.reason
    assert not sleeve_correlation_gate(pd.Series(50.0, index=idx), {"trend": base}).passed
