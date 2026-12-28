"""Loop 2 proofs: strict trade-through fills in the shadow book, and an
allocator that honours eligibility, caps, the breaker multiplier and the
Article III sizing limits."""
import math

import numpy as np
import pandas as pd
import pytest

from kernel.circuit_breaker import BreakerLimits
from shadow.shadow_book import (
    KELLY_CAP, MAX_STOP_RISK_PCT,
    Fill, OrderStatus, ShadowBook, ShadowOrder, Side,
    allocate_pods, kelly_fraction, position_size_fraction, rolling_expectancy,
)

T0 = pd.Timestamp("2026-12-01 00:00", tz="UTC")


def t(minutes: int) -> pd.Timestamp:
    return T0 + pd.Timedelta(minutes=minutes)


def bar(minutes: int, low: float, high: float, open_=None, close=None) -> dict:
    open_ = low if open_ is None else open_
    close = high if close is None else close
    return {"timestamp": t(minutes), "open": open_, "high": high, "low": low, "close": close}


def trade(minutes: int, price: float, qty: float = 1.0) -> dict:
    return {"timestamp": t(minutes), "price": price, "qty": qty}


def buy(order_id="b1", limit=100.0, placed=0, expires=None, qty=2.0) -> ShadowOrder:
    return ShadowOrder(order_id, "sleeve_a", Side.BUY, limit, qty, t(placed),
                       None if expires is None else t(expires))


def sell(order_id="s1", limit=100.0, placed=0, expires=None, qty=2.0) -> ShadowOrder:
    return ShadowOrder(order_id, "sleeve_a", Side.SELL, limit, qty, t(placed),
                       None if expires is None else t(expires))


# --------------------------------------------------------------------------- #
# Part A — trade-through fills
# --------------------------------------------------------------------------- #
class TestTradeThrough:
    def test_touch_at_limit_is_not_a_fill_buy(self):
        book = ShadowBook()
        book.place(buy(limit=100.0))
        assert book.on_trade(trade(1, 100.0)) == []
        assert book.on_bar(bar(2, low=100.0, high=105.0)) == []
        assert book.status("b1") is OrderStatus.OPEN
        assert book.fills() == []

    def test_touch_at_limit_is_not_a_fill_sell(self):
        book = ShadowBook()
        book.place(sell(limit=100.0))
        assert book.on_trade(trade(1, 100.0)) == []
        assert book.on_bar(bar(2, low=95.0, high=100.0)) == []
        assert book.status("s1") is OrderStatus.OPEN

    def test_strict_trade_through_fills_at_limit_not_trigger_price(self):
        book = ShadowBook()
        book.place(buy(limit=100.0, qty=3.0))
        fills = book.on_trade(trade(1, 99.5))
        assert len(fills) == 1
        f = fills[0]
        assert isinstance(f, Fill)
        assert f.price == 100.0          # maker fill at the limit
        assert f.trigger_price == 99.5   # the print that traded through
        assert f.qty == 3.0
        assert f.filled_at == t(1)
        assert f.side is Side.BUY and f.sleeve == "sleeve_a" and f.order_id == "b1"
        assert book.status("b1") is OrderStatus.FILLED
        assert book.open_orders() == []

    def test_bar_trade_through_uses_bar_extreme_as_trigger(self):
        book = ShadowBook()
        book.place(buy(limit=100.0))
        book.place(sell("s1", limit=110.0))
        fills = book.on_bar(bar(1, low=99.0, high=111.0, open_=105.0, close=105.0))
        by_id = {f.order_id: f for f in fills}
        assert set(by_id) == {"b1", "s1"}
        assert by_id["b1"].price == 100.0 and by_id["b1"].trigger_price == 99.0
        assert by_id["s1"].price == 110.0 and by_id["s1"].trigger_price == 111.0

    def test_same_timestamp_placement_does_not_fill(self):
        book = ShadowBook()
        book.place(buy(limit=100.0, placed=5))
        # Print at the same instant as placement trades well through — still no fill.
        assert book.on_trade(trade(5, 90.0)) == []
        assert book.on_bar(bar(5, low=80.0, high=120.0)) == []
        assert book.status("b1") is OrderStatus.OPEN
        # The very next print does fill.
        assert len(book.on_trade(trade(6, 99.0))) == 1

    def test_print_before_placement_does_not_fill(self):
        book = ShadowBook()
        book.place(buy(limit=100.0, placed=10))
        assert book.on_trade(trade(5, 50.0)) == []
        assert book.status("b1") is OrderStatus.OPEN

    def test_expiry_beats_fill_on_same_print(self):
        book = ShadowBook()
        book.place(buy(limit=100.0, placed=0, expires=10))
        fills = book.on_trade(trade(10, 90.0))  # expires AND trades through at t=10
        assert fills == []
        assert book.status("b1") is OrderStatus.EXPIRED
        assert book.fills() == []
        # Later prints can't resurrect it.
        assert book.on_trade(trade(11, 80.0)) == []
        assert book.status("b1") is OrderStatus.EXPIRED

    def test_fill_just_before_expiry_counts(self):
        book = ShadowBook()
        book.place(buy(limit=100.0, placed=0, expires=10))
        assert len(book.on_trade(trade(9, 99.0))) == 1
        assert book.status("b1") is OrderStatus.FILLED

    def test_expiry_without_trade_through_marks_expired(self):
        book = ShadowBook()
        book.place(sell(limit=100.0, placed=0, expires=10))
        assert book.on_bar(bar(12, low=95.0, high=99.0)) == []
        assert book.status("s1") is OrderStatus.EXPIRED

    def test_buy_sell_symmetry(self):
        for side, limit, through, touch, wrong in (
            (Side.BUY, 100.0, 99.0, 100.0, 101.0),
            (Side.SELL, 100.0, 101.0, 100.0, 99.0),
        ):
            book = ShadowBook()
            book.place(ShadowOrder("o", "s", side, limit, 1.0, t(0)))
            assert book.on_trade(trade(1, wrong)) == []
            assert book.on_trade(trade(2, touch)) == []
            fills = book.on_trade(trade(3, through))
            assert len(fills) == 1 and fills[0].price == limit and fills[0].trigger_price == through
            assert fills[0].side is side

    def test_cancel_then_print_does_not_fill(self):
        book = ShadowBook()
        book.place(buy(limit=100.0))
        book.cancel("b1")
        assert book.status("b1") is OrderStatus.CANCELLED
        assert book.on_trade(trade(1, 50.0)) == []
        assert book.fills() == []
        assert book.open_orders() == []

    def test_cancel_non_open_order_raises(self):
        book = ShadowBook()
        book.place(buy(limit=100.0))
        book.on_trade(trade(1, 99.0))
        with pytest.raises(ValueError):
            book.cancel("b1")
        with pytest.raises(ValueError):
            book.cancel("does-not-exist")

    def test_order_fills_at_most_once(self):
        book = ShadowBook()
        book.place(buy(limit=100.0))
        assert len(book.on_trade(trade(1, 99.0))) == 1
        assert book.on_trade(trade(2, 90.0)) == []
        assert book.on_bar(bar(3, low=50.0, high=60.0)) == []
        assert len(book.fills()) == 1

    def test_bar_and_trade_paths_agree(self):
        """A bar whose low/high equals a sequence of trade prices produces the
        same fills (same ids, prices, triggers) as feeding those trades."""
        orders = [
            ("b_through", Side.BUY, 100.0), ("b_touch", Side.BUY, 98.0), ("b_miss", Side.BUY, 90.0),
            ("s_through", Side.SELL, 104.0), ("s_touch", Side.SELL, 106.0), ("s_miss", Side.SELL, 120.0),
        ]
        prices = [101.0, 98.0, 106.0, 103.0]  # low 98, high 106

        bar_book, trade_book = ShadowBook(), ShadowBook()
        for oid, side, limit in orders:
            bar_book.place(ShadowOrder(oid, "s", side, limit, 1.0, t(0)))
            trade_book.place(ShadowOrder(oid, "s", side, limit, 1.0, t(0)))

        bar_fills = bar_book.on_bar(bar(1, low=min(prices), high=max(prices), open_=101.0, close=103.0))
        trade_fills = []
        for p in prices:
            trade_fills += trade_book.on_trade(trade(1, p))

        key = lambda f: (f.order_id, f.price, f.trigger_price, f.side)  # noqa: E731
        assert sorted(map(key, bar_fills)) == sorted(map(key, trade_fills))
        assert {f.order_id for f in bar_fills} == {"b_through", "s_through"}
        for oid in ("b_touch", "b_miss", "s_touch", "s_miss"):
            assert bar_book.status(oid) is OrderStatus.OPEN
            assert trade_book.status(oid) is OrderStatus.OPEN

    def test_accepts_objects_as_well_as_dicts(self):
        class B:  # arbitrary attribute bag, e.g. a namedtuple row
            timestamp, open, high, low, close = t(1), 100.0, 101.0, 99.0, 100.5

        book = ShadowBook()
        book.place(buy(limit=99.5))
        assert len(book.on_bar(B())) == 1

    def test_out_of_order_print_raises(self):
        book = ShadowBook()
        book.on_trade(trade(10, 100.0))
        with pytest.raises(ValueError):
            book.on_trade(trade(9, 100.0))
        book.on_trade(trade(10, 100.0))  # equal timestamp is allowed


class TestOrderValidation:
    @pytest.mark.parametrize("kwargs", [
        {"qty": 0.0}, {"qty": -1.0}, {"qty": float("nan")}, {"qty": float("inf")},
        {"limit": 0.0}, {"limit": -5.0}, {"limit": float("nan")},
    ])
    def test_rejects_bad_qty_or_price(self, kwargs):
        with pytest.raises(ValueError):
            buy(**kwargs)

    def test_rejects_duplicate_order_id(self):
        book = ShadowBook()
        book.place(buy("dup"))
        with pytest.raises(ValueError):
            book.place(sell("dup"))

    def test_rejects_expiry_not_after_placement(self):
        with pytest.raises(ValueError):
            ShadowOrder("x", "s", Side.BUY, 100.0, 1.0, t(5), t(5))

    def test_rejects_non_side(self):
        with pytest.raises(ValueError):
            ShadowOrder("x", "s", "BUY", 100.0, 1.0, t(0))

    def test_rejects_malformed_bar(self):
        book = ShadowBook()
        with pytest.raises(ValueError):
            book.on_bar(bar(1, low=105.0, high=100.0))
        with pytest.raises(ValueError):
            book.on_bar({"timestamp": t(1), "open": 1.0, "high": 1.0, "low": float("nan"), "close": 1.0})
        with pytest.raises(ValueError):
            book.on_trade({"timestamp": t(1), "price": 100.0})  # missing qty

    def test_unknown_status_raises(self):
        with pytest.raises(ValueError):
            ShadowBook().status("nope")

    def test_fills_and_orders_are_frozen(self):
        o = buy()
        with pytest.raises(Exception):
            o.qty = 5.0  # type: ignore[misc]


# --------------------------------------------------------------------------- #
# Part B — rolling expectancy
# --------------------------------------------------------------------------- #
AS_OF = pd.Timestamp("2026-12-28 00:00", tz="UTC")


def trades_df(rows):
    return pd.DataFrame(rows, columns=["closed_at", "pod", "return_bps"])


def make_pod(pod, n, mean, days_back_start=1, spread=5.0, seed=0):
    rng = np.random.default_rng(seed)
    rets = mean + rng.normal(0, spread, n) - 0.0
    rets = rets - rets.mean() + mean  # exact mean
    times = [AS_OF - pd.Timedelta(days=days_back_start, hours=i) for i in range(n)]
    return [(ts, pod, float(r)) for ts, r in zip(times, rets)]


class TestRollingExpectancy:
    def test_columns_and_basic_stats(self):
        rows = make_pod("alpha", 25, 10.0) + make_pod("beta", 25, -3.0, seed=1) + make_pod("gamma", 5, 50.0)
        stats = rolling_expectancy(trades_df(rows), AS_OF, 30, 20)
        assert list(stats.columns) == ["n_trades", "expectancy_bps", "hit_rate", "std_bps", "eligible"]
        assert list(stats.index) == ["alpha", "beta", "gamma"]
        assert stats.loc["alpha", "n_trades"] == 25
        assert math.isclose(stats.loc["alpha", "expectancy_bps"], 10.0)
        assert bool(stats.loc["alpha", "eligible"]) is True
        assert bool(stats.loc["beta", "eligible"]) is False      # negative expectancy
        assert bool(stats.loc["gamma", "eligible"]) is False     # too few trades
        assert 0.0 <= stats.loc["alpha", "hit_rate"] <= 1.0
        assert stats.loc["alpha", "std_bps"] > 0

    def test_window_boundaries_inclusive_both_ends_and_future_excluded(self):
        start = AS_OF - pd.Timedelta(days=30)
        rows = [
            (start, "p", 1.0),                                   # exactly window start: in
            (start - pd.Timedelta(seconds=1), "p", 1000.0),      # one second too old: out
            (AS_OF, "p", 1.0),                                   # exactly as_of: in
            (AS_OF + pd.Timedelta(seconds=1), "p", 1000.0),      # future: out
            (AS_OF - pd.Timedelta(days=15), "p", 1.0),           # mid-window: in
        ]
        stats = rolling_expectancy(trades_df(rows), AS_OF, window_days=30, min_trades=1)
        assert stats.loc["p", "n_trades"] == 3
        assert math.isclose(stats.loc["p", "expectancy_bps"], 1.0)

    def test_pod_with_no_trades_in_window_is_reported_ineligible(self):
        rows = [(AS_OF - pd.Timedelta(days=45), "stale", 50.0)] + make_pod("live", 20, 5.0)
        stats = rolling_expectancy(trades_df(rows), AS_OF)
        assert stats.loc["stale", "n_trades"] == 0
        assert bool(stats.loc["stale", "eligible"]) is False
        assert bool(stats.loc["live", "eligible"]) is True

    def test_min_trades_boundary(self):
        rows = make_pod("p", 20, 2.0)
        assert bool(rolling_expectancy(trades_df(rows), AS_OF, 30, 20).loc["p", "eligible"]) is True
        assert bool(rolling_expectancy(trades_df(rows), AS_OF, 30, 21).loc["p", "eligible"]) is False

    def test_zero_expectancy_is_not_eligible(self):
        rows = [(AS_OF - pd.Timedelta(hours=i), "flat", 0.0) for i in range(30)]
        assert bool(rolling_expectancy(trades_df(rows), AS_OF).loc["flat", "eligible"]) is False

    def test_rejects_bad_input(self):
        good = trades_df(make_pod("p", 5, 1.0))
        with pytest.raises(ValueError):
            rolling_expectancy(good.drop(columns=["pod"]), AS_OF)
        with pytest.raises(ValueError):
            rolling_expectancy(good, AS_OF, window_days=0)
        with pytest.raises(ValueError):
            rolling_expectancy(good, AS_OF, min_trades=0)
        bad = good.copy()
        bad.loc[0, "return_bps"] = float("nan")
        with pytest.raises(ValueError):
            rolling_expectancy(bad, AS_OF)


# --------------------------------------------------------------------------- #
# Part B — allocator
# --------------------------------------------------------------------------- #
def stats_from(pods: dict[str, tuple[int, float]], min_trades=20) -> pd.DataFrame:
    """pods: name -> (n_trades, expectancy_bps)."""
    rows = []
    for name, (n, e) in pods.items():
        rows.append((name, n, e, 0.5, 1.0, bool(n >= min_trades and e > 0)))
    return pd.DataFrame(rows, columns=["pod", "n_trades", "expectancy_bps", "hit_rate",
                                       "std_bps", "eligible"]).set_index("pod")


class TestAllocatePods:
    def test_ineligible_pods_get_exactly_zero(self):
        stats = stats_from({"neg": (50, -5.0), "few": (3, 40.0), "ok": (30, 10.0), "ok2": (30, 10.0)})
        w = allocate_pods(stats, max_pod_fraction=0.5)
        assert w["neg"] == 0.0 and w["few"] == 0.0
        assert math.isclose(w["ok"], 0.5) and math.isclose(w["ok2"], 0.5)
        assert set(w) == set(stats.index)

    def test_proportional_to_expectancy_when_uncapped(self):
        stats = stats_from({"a": (30, 10.0), "b": (30, 20.0), "c": (30, 30.0), "d": (30, 40.0)})
        w = allocate_pods(stats, max_pod_fraction=0.40)
        assert math.isclose(w["a"], 0.1) and math.isclose(w["b"], 0.2)
        assert math.isclose(w["c"], 0.3) and math.isclose(w["d"], 0.4)
        assert math.isclose(sum(w.values()), 1.0)

    def test_cap_binds_and_excess_is_redistributed(self):
        stats = stats_from({"whale": (30, 90.0), "a": (30, 5.0), "b": (30, 5.0)})
        w = allocate_pods(stats, max_pod_fraction=0.40)
        assert math.isclose(w["whale"], 0.40)
        assert math.isclose(w["a"], 0.30) and math.isclose(w["b"], 0.30)
        assert sum(w.values()) <= 1.0 + 1e-12
        assert all(v <= 0.40 + 1e-12 for v in w.values())

    def test_iterative_capping(self):
        # After the first cap, "mid" would exceed the cap too — it must also be pinned.
        stats = stats_from({"big": (30, 80.0), "mid": (30, 15.0), "small": (30, 5.0)})
        w = allocate_pods(stats, max_pod_fraction=0.40)
        assert math.isclose(w["big"], 0.40)
        assert math.isclose(w["mid"], 0.40)
        assert math.isclose(w["small"], 0.20)
        assert math.isclose(sum(w.values()), 1.0)

    def test_leftover_stays_in_cash_when_all_capped(self):
        stats = stats_from({"a": (30, 10.0), "b": (30, 10.0)})
        w = allocate_pods(stats, max_pod_fraction=0.30)
        assert math.isclose(w["a"], 0.30) and math.isclose(w["b"], 0.30)
        assert math.isclose(sum(w.values()), 0.60)  # 40% cash

    def test_single_eligible_pod_is_capped(self):
        stats = stats_from({"solo": (30, 10.0), "neg": (30, -1.0)})
        w = allocate_pods(stats, max_pod_fraction=0.40)
        assert math.isclose(w["solo"], 0.40) and w["neg"] == 0.0

    @pytest.mark.parametrize("mult", [1.0, 0.5, 0.0])
    def test_size_multiplier_scales_everything(self, mult):
        stats = stats_from({"a": (30, 10.0), "b": (30, 30.0), "c": (30, -2.0)})
        base = allocate_pods(stats, size_multiplier=1.0)
        w = allocate_pods(stats, size_multiplier=mult)
        for pod in stats.index:
            assert math.isclose(w[pod], base[pod] * mult, abs_tol=1e-12)
        assert sum(w.values()) <= 1.0 * mult + 1e-12

    def test_red_or_orange_multiplier_gives_all_zero(self):
        stats = stats_from({"a": (30, 10.0), "b": (30, 30.0)})
        w = allocate_pods(stats, size_multiplier=0.0)
        assert w == {"a": 0.0, "b": 0.0}

    def test_yellow_multiplier_matches_breaker_policy(self):
        stats = stats_from({"a": (30, 10.0), "b": (30, 10.0)})
        w = allocate_pods(stats, size_multiplier=BreakerLimits().yellow_size_multiplier)
        assert math.isclose(sum(w.values()), 0.5 * 0.8)  # 2 pods x 0.40 cap x 0.5

    def test_total_capital_fraction_bounds_sum(self):
        stats = stats_from({"a": (30, 10.0), "b": (30, 10.0), "c": (30, 10.0)})
        w = allocate_pods(stats, total_capital_fraction=0.6)
        assert math.isclose(sum(w.values()), 0.6)

    @pytest.mark.parametrize("seed", range(25))
    def test_random_stats_respect_invariants(self, seed):
        rng = np.random.default_rng(seed)
        n_pods = int(rng.integers(1, 9))
        pods = {f"pod{i}": (int(rng.integers(0, 60)), float(rng.normal(5, 20))) for i in range(n_pods)}
        stats = stats_from(pods)
        cap = float(rng.uniform(0.1, 0.6))
        mult = float(rng.choice([1.0, 0.5, 0.0]))
        budget = float(rng.uniform(0.3, 1.0))
        w = allocate_pods(stats, total_capital_fraction=budget, max_pod_fraction=cap, size_multiplier=mult)
        assert set(w) == set(stats.index)
        assert sum(w.values()) <= budget * mult + 1e-9
        for pod, (n, e) in pods.items():
            if not (n >= 20 and e > 0):
                assert w[pod] == 0.0
            assert 0.0 <= w[pod] <= cap * mult + 1e-9
        # Deterministic.
        assert w == allocate_pods(stats, total_capital_fraction=budget, max_pod_fraction=cap, size_multiplier=mult)

    def test_from_rolling_expectancy_end_to_end(self):
        rows = make_pod("alpha", 30, 12.0) + make_pod("beta", 30, 6.0, seed=1) + make_pod("dud", 30, -4.0, seed=2)
        stats = rolling_expectancy(trades_df(rows), AS_OF)
        w = allocate_pods(stats)
        assert w["dud"] == 0.0
        assert math.isclose(w["alpha"], 0.40)        # 2/3 share capped
        assert math.isclose(w["beta"], 0.40)         # takes the excess, also capped
        assert math.isclose(sum(w.values()), 0.80)

    def test_rejects_bad_parameters(self):
        stats = stats_from({"a": (30, 10.0)})
        for kw in ({"size_multiplier": 1.5}, {"size_multiplier": -0.1}, {"max_pod_fraction": 0.0},
                   {"max_pod_fraction": 1.1}, {"total_capital_fraction": 0.0}, {"total_capital_fraction": 2.0}):
            with pytest.raises(ValueError):
                allocate_pods(stats, **kw)
        with pytest.raises(ValueError):
            allocate_pods(stats.drop(columns=["eligible"]))


# --------------------------------------------------------------------------- #
# Part B — Article III sizing
# --------------------------------------------------------------------------- #
class TestSizing:
    def test_kelly_fraction_known_values(self):
        # p=0.6, b=1 -> f* = 0.6 - 0.4 = 0.2
        assert math.isclose(kelly_fraction(0.6, 10.0, 10.0), 0.2)
        # p=0.5, b=2 -> 0.5 - 0.25 = 0.25
        assert math.isclose(kelly_fraction(0.5, 20.0, 10.0), 0.25)
        # Negative edge clips to 0.
        assert kelly_fraction(0.3, 10.0, 10.0) == 0.0
        assert kelly_fraction(0.0, 10.0, 10.0) == 0.0
        assert kelly_fraction(1.0, 10.0, 10.0) == 1.0

    @pytest.mark.parametrize("args", [
        (-0.1, 10.0, 10.0), (1.1, 10.0, 10.0), (0.5, 0.0, 10.0), (0.5, 10.0, 0.0),
        (0.5, 10.0, -10.0), (float("nan"), 10.0, 10.0), (0.5, float("inf"), 10.0),
    ])
    def test_kelly_fraction_rejects_bad_input(self, args):
        with pytest.raises(ValueError):
            kelly_fraction(*args)

    def test_position_size_binding_constraint(self):
        # Kelly binds: 0.25 * 0.4 = 0.10 < 0.01 / 0.05 = 0.20
        assert math.isclose(position_size_fraction(0.4, 0.05), 0.10)
        # Stop binds: 0.25 * 1.0 = 0.25 > 0.01 / 0.10 = 0.10
        assert math.isclose(position_size_fraction(1.0, 0.10), 0.10)
        # Zero edge -> zero size.
        assert position_size_fraction(0.0, 0.02) == 0.0

    def test_position_size_rejects_non_positive_stop(self):
        with pytest.raises(ValueError):
            position_size_fraction(0.5, 0.0)
        with pytest.raises(ValueError):
            position_size_fraction(0.5, -0.01)
        with pytest.raises(ValueError):
            position_size_fraction(-0.1, 0.01)

    def test_caps_may_be_tightened_but_never_loosened(self):
        assert position_size_fraction(1.0, 0.5, kelly_cap=0.10) == pytest.approx(0.02)
        assert position_size_fraction(1.0, 0.01, max_stop_risk_pct=0.005) == pytest.approx(0.25)
        with pytest.raises(ValueError):
            position_size_fraction(1.0, 0.05, kelly_cap=0.26)
        with pytest.raises(ValueError):
            position_size_fraction(1.0, 0.05, kelly_cap=0.5)
        with pytest.raises(ValueError):
            position_size_fraction(1.0, 0.05, max_stop_risk_pct=0.011)
        with pytest.raises(ValueError):
            position_size_fraction(1.0, 0.05, kelly_cap=0.0)

    @pytest.mark.parametrize("win_rate", [0.3, 0.45, 0.5, 0.55, 0.6, 0.75, 0.9, 1.0])
    @pytest.mark.parametrize("payoff", [0.5, 1.0, 1.5, 2.0, 3.0, 5.0])
    @pytest.mark.parametrize("stop_pct", [0.002, 0.005, 0.01, 0.02, 0.05, 0.10, 0.25])
    def test_sizing_grid_never_exceeds_quarter_kelly_or_one_percent_stop_risk(self, win_rate, payoff, stop_pct):
        f_star = kelly_fraction(win_rate, 10.0 * payoff, 10.0)
        size = position_size_fraction(f_star, stop_pct)
        assert 0.0 <= f_star <= 1.0
        assert size >= 0.0
        assert size <= KELLY_CAP * f_star + 1e-15           # Article III.8
        assert size * stop_pct <= MAX_STOP_RISK_PCT + 1e-15  # Article III.9
        # Breaker multiplier on top never increases size (Article III.10).
        for mult in (1.0, 0.5, 0.0):
            assert size * mult <= size
