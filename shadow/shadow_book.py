"""Loop 2 — the shadow book and pod allocator (CLAUDE.md Article IV, Loop 2).

**This module is paper-only.** It never talks to an exchange, holds no
credentials and places no live orders (Article I.1). It consumes a stream of
market prints (bars or trades) and decides which *resting shadow orders* would
have been filled, then turns closed-trade history into a capital allocation
between pods. Any live connector that is written later must sit *behind*
``kernel/circuit_breaker.py`` and must consume this module's output; it must
never be called from here.

Two halves:

Part A — ``ShadowBook``: a limit-maker order book with a **strict
trade-through fill rule**. A resting BUY at limit ``P`` is filled only when a
*later* print trades strictly below ``P`` (trade price < P, or bar low < P). A
SELL at ``P`` fills only when a later print trades strictly above ``P``. A touch
(price == P) is never a fill: a maker at the touch is at the back of the queue
and would usually not have been filled. Fills are recorded at the limit price,
never at the triggering price, so shadow P&L cannot be flattered.

Part B — the allocator: 30-day rolling expectancy per pod
(``rolling_expectancy``), expectancy-proportional capital weights with a per-pod
cap (``allocate_pods``), and the two Article III sizing primitives
(``kelly_fraction`` and ``position_size_fraction``). Those two functions are the
desk's **only** sizing path: ``position_size_fraction`` refuses any cap looser
than quarter-Kelly or 1% stop risk, and the breaker's ``size_multiplier`` is
applied on top of them (Article III.10), never instead of them.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum
from typing import Any, Mapping

import numpy as np
import pandas as pd

# Article III limits. These are desk policy; tightening is allowed, loosening is not.
KELLY_CAP = 0.25
MAX_STOP_RISK_PCT = 0.01

DEFAULT_WINDOW_DAYS = 30
DEFAULT_MIN_TRADES = 20
DEFAULT_MAX_POD_FRACTION = 0.40


# --------------------------------------------------------------------------- #
# Part A — data model
# --------------------------------------------------------------------------- #
class Side(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderStatus(str, Enum):
    OPEN = "OPEN"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


def _is_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float, np.integer, np.floating))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _coerce_timestamp(value: Any, name: str) -> pd.Timestamp:
    """Accept anything ``pd.Timestamp`` accepts; reject missing / NaT."""
    if value is None:
        raise ValueError(f"{name} is required")
    try:
        ts = pd.Timestamp(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} is not a valid timestamp: {value!r}") from exc
    if pd.isna(ts):
        raise ValueError(f"{name} is NaT")
    return ts


@dataclass(frozen=True)
class ShadowOrder:
    """A resting limit-maker shadow order. Immutable once placed."""
    order_id: str
    sleeve: str
    side: Side
    limit_price: float
    qty: float
    placed_at: pd.Timestamp
    expires_at: pd.Timestamp | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.order_id, str) or not self.order_id:
            raise ValueError("order_id must be a non-empty string")
        if not isinstance(self.sleeve, str) or not self.sleeve:
            raise ValueError("sleeve must be a non-empty string")
        if not isinstance(self.side, Side):
            raise ValueError(f"side must be a Side enum, got {self.side!r}")
        if not _is_finite_number(self.limit_price) or self.limit_price <= 0:
            raise ValueError(f"limit_price must be a finite number > 0, got {self.limit_price!r}")
        if not _is_finite_number(self.qty) or self.qty <= 0:
            raise ValueError(f"qty must be a finite number > 0, got {self.qty!r}")
        object.__setattr__(self, "limit_price", float(self.limit_price))
        object.__setattr__(self, "qty", float(self.qty))
        object.__setattr__(self, "placed_at", _coerce_timestamp(self.placed_at, "placed_at"))
        if self.expires_at is not None:
            expires = _coerce_timestamp(self.expires_at, "expires_at")
            if expires <= self.placed_at:
                raise ValueError("expires_at must be strictly after placed_at")
            object.__setattr__(self, "expires_at", expires)


@dataclass(frozen=True)
class Fill:
    """A shadow fill. ``price`` is always the order's limit price (maker fill)."""
    order_id: str
    sleeve: str
    side: Side
    price: float
    qty: float
    filled_at: pd.Timestamp
    trigger_price: float  # the print that traded *through* the limit


@dataclass(frozen=True)
class Bar:
    timestamp: pd.Timestamp
    open: float
    high: float
    low: float
    close: float


@dataclass(frozen=True)
class Trade:
    timestamp: pd.Timestamp
    price: float
    qty: float


def _field(obj: Any, name: str) -> Any:
    """Read ``name`` from a dict or an attribute-bearing object."""
    if isinstance(obj, Mapping):
        if name not in obj:
            raise ValueError(f"print is missing field {name!r}")
        return obj[name]
    if not hasattr(obj, name):
        raise ValueError(f"print is missing field {name!r}")
    return getattr(obj, name)


def _as_bar(bar: Any) -> Bar:
    ts = _coerce_timestamp(_field(bar, "timestamp"), "bar.timestamp")
    values = {}
    for name in ("open", "high", "low", "close"):
        v = _field(bar, name)
        if not _is_finite_number(v) or v <= 0:
            raise ValueError(f"bar.{name} must be a finite number > 0, got {v!r}")
        values[name] = float(v)
    if values["low"] > values["high"]:
        raise ValueError(f"bar.low ({values['low']}) exceeds bar.high ({values['high']})")
    if not (values["low"] <= values["open"] <= values["high"]):
        raise ValueError("bar.open lies outside [low, high]")
    if not (values["low"] <= values["close"] <= values["high"]):
        raise ValueError("bar.close lies outside [low, high]")
    return Bar(ts, values["open"], values["high"], values["low"], values["close"])


def _as_trade(trade: Any) -> Trade:
    ts = _coerce_timestamp(_field(trade, "timestamp"), "trade.timestamp")
    price = _field(trade, "price")
    qty = _field(trade, "qty")
    if not _is_finite_number(price) or price <= 0:
        raise ValueError(f"trade.price must be a finite number > 0, got {price!r}")
    if not _is_finite_number(qty) or qty <= 0:
        raise ValueError(f"trade.qty must be a finite number > 0, got {qty!r}")
    return Trade(ts, float(price), float(qty))


# --------------------------------------------------------------------------- #
# Part A — the shadow book
# --------------------------------------------------------------------------- #
class ShadowBook:
    """Limit-maker shadow order book with strict trade-through fills.

    Fill rule, evaluated on every incoming print (bar or trade) against every
    OPEN order, in deterministic order (``placed_at``, then ``order_id``):

    1. ``print.timestamp >= order.expires_at``  -> EXPIRED (checked first; an
       order cannot fill on the print that expires it).
    2. ``order.placed_at >= print.timestamp``   -> skip (an order never fills on
       the print it was placed on; it must rest first).
    3. BUY fills iff the print's lowest traded price is **strictly below** the
       limit; SELL fills iff the highest traded price is **strictly above** it.
       A touch is not a fill. Fill price is the limit price; ``trigger_price``
       records the print's extreme that caused it.

    Fills are full and happen at most once per order. The book never emits an
    order to anything: it is a paper record (Article I.1).
    """

    def __init__(self) -> None:
        self._orders: dict[str, ShadowOrder] = {}
        self._status: dict[str, OrderStatus] = {}
        self._fills: list[Fill] = []
        self._last_print_ts: pd.Timestamp | None = None

    # -- order entry --------------------------------------------------------
    def place(self, order: ShadowOrder) -> ShadowOrder:
        if not isinstance(order, ShadowOrder):
            raise ValueError("place() expects a ShadowOrder")
        if order.order_id in self._orders:
            raise ValueError(f"duplicate order_id {order.order_id!r}")
        self._orders[order.order_id] = order
        self._status[order.order_id] = OrderStatus.OPEN
        return order

    def cancel(self, order_id: str) -> None:
        """Cancel an OPEN order. Cancelling a non-OPEN order is an error."""
        status = self.status(order_id)
        if status is not OrderStatus.OPEN:
            raise ValueError(f"order {order_id!r} is {status.value}, not OPEN; cannot cancel")
        self._status[order_id] = OrderStatus.CANCELLED

    # -- read side ----------------------------------------------------------
    def status(self, order_id: str) -> OrderStatus:
        if order_id not in self._status:
            raise ValueError(f"unknown order_id {order_id!r}")
        return self._status[order_id]

    def order(self, order_id: str) -> ShadowOrder:
        if order_id not in self._orders:
            raise ValueError(f"unknown order_id {order_id!r}")
        return self._orders[order_id]

    def open_orders(self) -> list[ShadowOrder]:
        return [self._orders[oid] for oid in self._open_ids()]

    def fills(self) -> list[Fill]:
        return list(self._fills)

    # -- market prints ------------------------------------------------------
    def on_bar(self, bar: Any) -> list[Fill]:
        """Process one OHLC bar (dict or object with timestamp/open/high/low/close)."""
        b = _as_bar(bar)
        return self._match(b.timestamp, low=b.low, high=b.high)

    def on_trade(self, trade: Any) -> list[Fill]:
        """Process one trade print (dict or object with timestamp/price/qty)."""
        t = _as_trade(trade)
        return self._match(t.timestamp, low=t.price, high=t.price)

    # -- internals ----------------------------------------------------------
    def _open_ids(self) -> list[str]:
        ids = [oid for oid, st in self._status.items() if st is OrderStatus.OPEN]
        ids.sort(key=lambda oid: (self._orders[oid].placed_at, oid))
        return ids

    def _match(self, ts: pd.Timestamp, *, low: float, high: float) -> list[Fill]:
        if self._last_print_ts is not None and ts < self._last_print_ts:
            raise ValueError(
                f"out-of-order print: {ts} is before the last print {self._last_print_ts}"
            )
        self._last_print_ts = ts

        new_fills: list[Fill] = []
        for oid in self._open_ids():
            order = self._orders[oid]

            # 1. Expiry beats fill on the same print.
            if order.expires_at is not None and ts >= order.expires_at:
                self._status[oid] = OrderStatus.EXPIRED
                continue

            # 2. An order must rest before it can fill.
            if order.placed_at >= ts:
                continue

            # 3. Strict trade-through.
            if order.side is Side.BUY and low < order.limit_price:
                trigger = low
            elif order.side is Side.SELL and high > order.limit_price:
                trigger = high
            else:
                continue

            fill = Fill(
                order_id=oid,
                sleeve=order.sleeve,
                side=order.side,
                price=order.limit_price,
                qty=order.qty,
                filled_at=ts,
                trigger_price=trigger,
            )
            self._status[oid] = OrderStatus.FILLED
            self._fills.append(fill)
            new_fills.append(fill)
        return new_fills


# --------------------------------------------------------------------------- #
# Part B — rolling expectancy and pod allocation
# --------------------------------------------------------------------------- #
REQUIRED_TRADE_COLUMNS = ("closed_at", "pod", "return_bps")
EXPECTANCY_COLUMNS = ("n_trades", "expectancy_bps", "hit_rate", "std_bps", "eligible")


def rolling_expectancy(
    trades: pd.DataFrame,
    as_of: Any,
    window_days: int = DEFAULT_WINDOW_DAYS,
    min_trades: int = DEFAULT_MIN_TRADES,
) -> pd.DataFrame:
    """Per-pod expectancy over the trailing ``window_days`` ending at ``as_of``.

    Only trades with ``as_of - window_days <= closed_at <= as_of`` count (both
    ends inclusive). Trades closed after ``as_of`` are ignored, so the function
    can be replayed historically without look-ahead. ``return_bps`` must be net
    of fees and slippage (Article II.5 — gross numbers never reach the allocator).

    Returns a DataFrame indexed by pod (sorted by name) with every pod that
    appears in ``trades``, so pods with no trades in the window are reported
    with ``n_trades == 0`` and ``eligible == False`` rather than silently
    dropped. ``std_bps`` is the sample standard deviation (NaN for n < 2).
    ``eligible`` is ``n_trades >= min_trades and expectancy_bps > 0``.
    """
    if not isinstance(trades, pd.DataFrame):
        raise ValueError("trades must be a pandas DataFrame")
    missing = [c for c in REQUIRED_TRADE_COLUMNS if c not in trades.columns]
    if missing:
        raise ValueError(f"trades is missing columns: {missing}")
    if int(window_days) != window_days or window_days < 1:
        raise ValueError(f"window_days must be a positive integer, got {window_days!r}")
    if int(min_trades) != min_trades or min_trades < 1:
        raise ValueError(f"min_trades must be a positive integer, got {min_trades!r}")

    as_of_ts = _coerce_timestamp(as_of, "as_of")
    window_start = as_of_ts - pd.Timedelta(days=int(window_days))

    pods = trades["pod"]
    if pods.isna().any():
        raise ValueError("trades.pod contains missing values")
    pods = pods.astype(str)
    returns = pd.to_numeric(trades["return_bps"], errors="coerce")
    if not np.all(np.isfinite(returns.to_numpy(dtype=float))):
        raise ValueError("trades.return_bps contains non-finite or non-numeric values")
    closed = pd.to_datetime(trades["closed_at"])
    if closed.isna().any():
        raise ValueError("trades.closed_at contains NaT / unparseable values")

    in_window = (closed >= window_start) & (closed <= as_of_ts)
    all_pods = sorted(pods.unique().tolist())

    rows = []
    for pod in all_pods:
        r = returns[(pods == pod) & in_window].to_numpy(dtype=float)
        n = int(r.size)
        if n == 0:
            expectancy, hit, std = float("nan"), float("nan"), float("nan")
        else:
            expectancy = float(r.mean())
            hit = float((r > 0).mean())
            std = float(r.std(ddof=1)) if n > 1 else float("nan")
        eligible = bool(n >= min_trades and np.isfinite(expectancy) and expectancy > 0)
        rows.append((pod, n, expectancy, hit, std, eligible))

    stats = pd.DataFrame(rows, columns=["pod", *EXPECTANCY_COLUMNS]).set_index("pod")
    stats["n_trades"] = stats["n_trades"].astype(int)
    stats["eligible"] = stats["eligible"].astype(bool)
    return stats


def allocate_pods(
    stats: pd.DataFrame,
    *,
    total_capital_fraction: float = 1.0,
    max_pod_fraction: float = DEFAULT_MAX_POD_FRACTION,
    size_multiplier: float = 1.0,
) -> dict[str, float]:
    """Expectancy-proportional capital weights with a per-pod cap.

    * Only ``eligible`` pods receive capital; every other pod maps to exactly 0.0.
    * Raw weights are ``expectancy_bps / sum(expectancy_bps)`` across eligible
      pods, scaled to ``total_capital_fraction``.
    * Any pod above ``max_pod_fraction`` is pinned to the cap and its excess is
      redistributed proportionally to the still-uncapped pods, iteratively,
      until nothing exceeds the cap. If every pod is capped the leftover stays
      in cash: the sum of weights may be *less* than the budget, never more.
    * Everything is then multiplied by ``size_multiplier`` — the value returned
      by ``CircuitBreaker.evaluate`` (1.0 GREEN, 0.5 YELLOW, 0.0 ORANGE/RED).
      Per Article III.10 this is applied on top of the Kelly / stop-risk caps
      that already bound each trade; it never replaces them.

    Guarantees: ``sum(weights) <= total_capital_fraction * size_multiplier``,
    deterministic output (pods iterated in sorted name order).
    """
    if not isinstance(stats, pd.DataFrame):
        raise ValueError("stats must be a pandas DataFrame (from rolling_expectancy)")
    for col in ("expectancy_bps", "eligible"):
        if col not in stats.columns:
            raise ValueError(f"stats is missing column {col!r}")
    if not _is_finite_number(total_capital_fraction) or not 0.0 < total_capital_fraction <= 1.0:
        raise ValueError(f"total_capital_fraction must be in (0, 1], got {total_capital_fraction!r}")
    if not _is_finite_number(max_pod_fraction) or not 0.0 < max_pod_fraction <= 1.0:
        raise ValueError(f"max_pod_fraction must be in (0, 1], got {max_pod_fraction!r}")
    if not _is_finite_number(size_multiplier) or not 0.0 <= size_multiplier <= 1.0:
        raise ValueError(f"size_multiplier must be in [0, 1], got {size_multiplier!r}")
    if stats.index.has_duplicates:
        raise ValueError("stats index (pod) has duplicates")

    pods = sorted(str(p) for p in stats.index)
    weights: dict[str, float] = {p: 0.0 for p in pods}

    eligible = [
        p for p in pods
        if bool(stats.loc[p, "eligible"])
        and _is_finite_number(stats.loc[p, "expectancy_bps"])
        and float(stats.loc[p, "expectancy_bps"]) > 0
    ]
    if not eligible or size_multiplier == 0.0:
        return weights

    budget = float(total_capital_fraction)
    cap = float(max_pod_fraction)
    exp = {p: float(stats.loc[p, "expectancy_bps"]) for p in eligible}

    capped: dict[str, float] = {}
    free = list(eligible)
    remaining = budget
    # Iterative water-filling: pin over-cap pods, re-spread their excess.
    while free:
        total_exp = sum(exp[p] for p in free)
        proposal = {p: remaining * exp[p] / total_exp for p in free}
        over = [p for p in free if proposal[p] > cap]
        if not over:
            capped.update(proposal)
            break
        for p in over:
            capped[p] = cap
            remaining -= cap
        free = [p for p in free if p not in over]
        if remaining <= 0:
            break
    # ``free`` empty with remaining > 0: every pod is at the cap; cash keeps the rest.

    total = sum(capped.values())
    if total > budget:  # floating-point guard only; the algorithm never exceeds by design
        scale = budget / total
        capped = {p: w * scale for p, w in capped.items()}

    for p, w in capped.items():
        weights[p] = float(min(w, cap) * size_multiplier)
    return weights


# --------------------------------------------------------------------------- #
# Part B — Article III sizing primitives (the only sizing path)
# --------------------------------------------------------------------------- #
def kelly_fraction(win_rate: float, avg_win_bps: float, avg_loss_bps: float) -> float:
    """Full Kelly ``f* = p - (1 - p) / b`` with ``b = avg_win / avg_loss``, clipped at 0.

    ``avg_loss_bps`` is the *magnitude* of the average losing trade (> 0).
    Inputs must come from out-of-sample fold results only (Article III.8).
    The result is the *full* Kelly fraction; callers must pass it through
    ``position_size_fraction`` which applies the quarter-Kelly cap.
    """
    if not _is_finite_number(win_rate) or not 0.0 <= win_rate <= 1.0:
        raise ValueError(f"win_rate must be in [0, 1], got {win_rate!r}")
    if not _is_finite_number(avg_win_bps) or avg_win_bps <= 0:
        raise ValueError(f"avg_win_bps must be a finite number > 0, got {avg_win_bps!r}")
    if not _is_finite_number(avg_loss_bps) or avg_loss_bps <= 0:
        raise ValueError(
            f"avg_loss_bps must be a finite magnitude > 0, got {avg_loss_bps!r}"
        )
    b = float(avg_win_bps) / float(avg_loss_bps)
    f_star = float(win_rate) - (1.0 - float(win_rate)) / b
    return max(0.0, f_star)


def position_size_fraction(
    kelly_f: float,
    stop_distance_pct: float,
    *,
    kelly_cap: float = KELLY_CAP,
    max_stop_risk_pct: float = MAX_STOP_RISK_PCT,
) -> float:
    """Capital fraction for one position under Article III rules 8 and 9.

    ``min(kelly_cap * kelly_f, max_stop_risk_pct / stop_distance_pct)``:
    quarter-Kelly of the full Kelly fraction, or the size at which a stop
    ``stop_distance_pct`` away loses exactly ``max_stop_risk_pct`` of equity,
    whichever is smaller. The caps may be tightened per call but never loosened
    beyond the constitutional 0.25 and 0.01; a looser value is a ``ValueError``.
    The breaker's ``size_multiplier`` is applied by the caller *on top of* this
    result (Article III.10).
    """
    if not _is_finite_number(kelly_f) or kelly_f < 0:
        raise ValueError(f"kelly_f must be a finite number >= 0, got {kelly_f!r}")
    if not _is_finite_number(stop_distance_pct) or stop_distance_pct <= 0:
        raise ValueError(f"stop_distance_pct must be a finite number > 0, got {stop_distance_pct!r}")
    if not _is_finite_number(kelly_cap) or not 0.0 < kelly_cap <= KELLY_CAP:
        raise ValueError(
            f"kelly_cap must be in (0, {KELLY_CAP}] (CLAUDE.md Article III.8), got {kelly_cap!r}"
        )
    if not _is_finite_number(max_stop_risk_pct) or not 0.0 < max_stop_risk_pct <= MAX_STOP_RISK_PCT:
        raise ValueError(
            f"max_stop_risk_pct must be in (0, {MAX_STOP_RISK_PCT}] (CLAUDE.md Article III.9), "
            f"got {max_stop_risk_pct!r}"
        )
    kelly_bound = float(kelly_cap) * float(kelly_f)
    stop_bound = float(max_stop_risk_pct) / float(stop_distance_pct)
    return float(min(kelly_bound, stop_bound))
