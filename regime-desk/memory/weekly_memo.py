"""Loop 4 — the Sunday Weekly Desk Memo (CLAUDE.md Article IV, "Memory").

``generate_weekly_memo`` turns ledger rows into a markdown memo for the
Monday..Sunday week that ends on a given Sunday. Every number in the memo is
computed from the ledger and nothing else: no recollection, no model call, no
wall clock. The same records and the same ``week_ending`` always produce the
same bytes, so memos can be diffed week over week and re-generated on demand.

Trades belong to a week by ``closed_at_utc`` (a trade is post-mortemed when it
closes). The window is ``[Monday 00:00:00Z, next Monday 00:00:00Z)``.

Sections, in order:

1. Week at a glance — trade count, net bps (sum and mean), hit rate, per-sleeve table.
2. Regime accuracy — predicted vs realized hit rate and a 4x4 confusion table.
3. Execution — mean expected vs realized slippage, the ratio, and the count of
   trades whose realized slippage exceeded 2x expected.
4. Process grades — counts per grade; every ``RULE_BREACH`` row listed in full.
5. Compounding — action items de-duplicated, with this-week and whole-ledger
   counts, so an item that keeps reappearing escalates instead of being forgotten.
6. Open questions for the human — auto-generated from fixed thresholds
   (negative sleeve expectancy, regime hit rate < 60%, slippage ratio > 1.5).

Article II.7 applies: nothing in this memo is an in-sample result; it is the
realized record of what the desk actually did.

CLI::

    python -m memory.weekly_memo --ledger memory/trade_ledger.jsonl --week-ending 2026-12-27 \\
        [--out reports/weekly/2026-12-27.md]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, OrderedDict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Sequence

from memory.ledger import (
    DEFAULT_LEDGER_PATH,
    PROCESS_GRADES,
    REGIMES,
    LedgerError,
    TradeRecord,
    read_ledger,
)

MEMO_TITLE = "Sunday Weekly Desk Memo"

# Desk policy thresholds for the auto-generated questions (section 6).
MIN_REGIME_HIT_RATE = 0.60
MAX_SLIPPAGE_RATIO = 1.50
# Section 3: a trade whose realized slippage exceeds this multiple of expected is flagged.
SLIPPAGE_BLOWOUT_MULTIPLE = 2.0

_WS = re.compile(r"\s+")


# --------------------------------------------------------------------------- #
# Window
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class WeekWindow:
    monday: date
    sunday: date

    @property
    def start(self) -> datetime:
        return datetime(self.monday.year, self.monday.month, self.monday.day, tzinfo=timezone.utc)

    @property
    def end_exclusive(self) -> datetime:
        return self.start + timedelta(days=7)

    def contains(self, rec: TradeRecord) -> bool:
        return self.start <= rec.closed_at < self.end_exclusive


def week_window(week_ending: date) -> WeekWindow:
    """Monday..Sunday window for a Sunday ``week_ending``; ``ValueError`` otherwise."""
    if isinstance(week_ending, datetime):
        week_ending = week_ending.date()
    if not isinstance(week_ending, date):
        raise TypeError(f"week_ending must be a datetime.date, got {type(week_ending).__name__}")
    if week_ending.weekday() != 6:
        raise ValueError(
            f"week_ending must be a Sunday; {week_ending.isoformat()} is a "
            f"{week_ending.strftime('%A')}. The desk memo is a Sunday memo."
        )
    return WeekWindow(monday=week_ending - timedelta(days=6), sunday=week_ending)


# --------------------------------------------------------------------------- #
# Formatting helpers (all deterministic)
# --------------------------------------------------------------------------- #
def _bps(x: float) -> str:
    return f"{x:+.1f}"


def _pct(numer: int, denom: int) -> str:
    return "n/a" if denom == 0 else f"{numer / denom:.0%}"


def _ratio(numer: float, denom: float) -> str:
    if denom == 0:
        return "n/a" if numer == 0 else "inf"
    return f"{numer / denom:.2f}x"


def _cell(text: str) -> str:
    """Escape a value for a markdown table cell."""
    return _WS.sub(" ", str(text)).replace("|", "\\|").strip()


def _table(headers: Sequence[str], rows: Iterable[Sequence[object]]) -> list[str]:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join(" --- " for _ in headers) + "|"]
    for row in rows:
        out.append("| " + " | ".join(_cell(str(c)) for c in row) + " |")
    return out


def normalize_action_item(text: str) -> str:
    """Whitespace-collapsed key used to de-duplicate action items."""
    return _WS.sub(" ", text).strip()


# --------------------------------------------------------------------------- #
# Section builders
# --------------------------------------------------------------------------- #
def _hits(recs: Sequence[TradeRecord]) -> int:
    return sum(1 for r in recs if r.return_bps > 0)


def _section_glance(week: Sequence[TradeRecord]) -> list[str]:
    lines = ["## 1. Week at a glance", ""]
    n = len(week)
    if n == 0:
        lines += ["No trades closed this week.", ""]
        return lines
    net = sum(r.return_bps for r in week)
    lines += [
        f"- Trades closed: **{n}**",
        f"- Net return: **{_bps(net)} bps** (mean {_bps(net / n)} bps per trade)",
        f"- Hit rate (return > 0): **{_pct(_hits(week), n)}** ({_hits(week)}/{n})",
        "",
    ]
    rows = []
    for sleeve in sorted({r.sleeve for r in week}):
        recs = [r for r in week if r.sleeve == sleeve]
        s_net = sum(r.return_bps for r in recs)
        rows.append((sleeve, len(recs), _bps(s_net), _bps(s_net / len(recs)), _pct(_hits(recs), len(recs))))
    lines += _table(("Sleeve", "Trades", "Net bps", "Mean bps", "Hit rate"), rows)
    lines.append("")
    return lines


def _section_regime(week: Sequence[TradeRecord]) -> list[str]:
    lines = ["## 2. Regime accuracy (Loop 1)", ""]
    n = len(week)
    hits = sum(1 for r in week if r.regime_hit)
    lines.append(f"- Predicted == realized: **{_pct(hits, n)}** ({hits}/{n})")
    if n == 0:
        lines.append("")
        return lines
    misses = Counter((r.predicted_regime, r.realized_regime) for r in week if not r.regime_hit)
    if misses:
        lines.append("- Misses: " + "; ".join(
            f"{p} -> {a} x{c}" for (p, a), c in sorted(misses.items())))
    lines.append("")
    lines.append("Confusion counts (rows = predicted, columns = realized):")
    lines.append("")
    conf = Counter((r.predicted_regime, r.realized_regime) for r in week)
    rows = [(p, *[conf[(p, a)] for a in REGIMES]) for p in REGIMES]
    lines += _table(("predicted \\ realized", *REGIMES), rows)
    lines.append("")
    return lines


def _section_execution(week: Sequence[TradeRecord]) -> tuple[list[str], float | None]:
    lines = ["## 3. Execution (Loop 2)", ""]
    n = len(week)
    if n == 0:
        lines += ["No fills to grade.", ""]
        return lines, None
    exp_mean = sum(r.expected_slippage_bps for r in week) / n
    real_mean = sum(r.realized_slippage_bps for r in week) / n
    ratio = None if exp_mean == 0 else real_mean / exp_mean
    blowouts = [r for r in week if r.realized_slippage_bps > SLIPPAGE_BLOWOUT_MULTIPLE * r.expected_slippage_bps]
    lines += [
        f"- Mean expected slippage: **{exp_mean:.2f} bps**",
        f"- Mean realized slippage: **{real_mean:.2f} bps**",
        f"- Realized / expected: **{_ratio(real_mean, exp_mean)}**",
        f"- Trades with realized > {SLIPPAGE_BLOWOUT_MULTIPLE:g}x expected: **{len(blowouts)}**"
        + (" (" + ", ".join(r.trade_id for r in blowouts) + ")" if blowouts else ""),
        "",
    ]
    return lines, ratio


def _section_grades(week: Sequence[TradeRecord]) -> list[str]:
    lines = ["## 4. Process grades", ""]
    counts = Counter(r.process_grade for r in week)
    lines += _table(("Grade", "Count"), [(g, counts.get(g, 0)) for g in PROCESS_GRADES])
    lines.append("")
    breaches = [r for r in week if r.process_grade == "RULE_BREACH"]
    if breaches:
        lines.append(f"### RULE_BREACH rows ({len(breaches)}) — listed in full")
        lines.append("")
        for r in breaches:
            lines.append(f"- `{r.trade_id}`")
            lines.append("")
            lines.append("  ```json")
            lines += ["  " + ln for ln in json.dumps(r.to_dict(), indent=2, ensure_ascii=True).splitlines()]
            lines.append("  ```")
            lines.append("")
    else:
        lines += ["No RULE_BREACH rows this week.", ""]
    return lines


def _section_compounding(week: Sequence[TradeRecord], ledger: Sequence[TradeRecord]) -> list[str]:
    lines = ["## 5. Compounding — action items", ""]
    week_counts = Counter(normalize_action_item(r.action_item) for r in week if r.action_item.strip())
    ledger_counts = Counter(normalize_action_item(r.action_item) for r in ledger if r.action_item.strip())
    if not week_counts:
        lines += ["No action items were raised this week.", ""]
        return lines
    # Most-repeated across the whole ledger first, then this week, then text (stable).
    ordered = sorted(week_counts, key=lambda k: (-ledger_counts[k], -week_counts[k], k))
    rows = []
    for item in ordered:
        total = ledger_counts[item]
        status = "new" if total == 1 else f"REPEAT x{total} — escalate"
        rows.append((item, week_counts[item], total, status))
    lines += _table(("Action item", "This week", "Whole ledger", "Status"), rows)
    lines.append("")
    return lines


def _section_questions(week: Sequence[TradeRecord], slip_ratio: float | None) -> list[str]:
    lines = ["## 6. Open questions for the human", ""]
    qs: list[str] = []
    for sleeve in sorted({r.sleeve for r in week}):
        recs = [r for r in week if r.sleeve == sleeve]
        mean = sum(r.return_bps for r in recs) / len(recs)
        if mean < 0:
            qs.append(
                f"Sleeve `{sleeve}` had negative weekly expectancy ({_bps(mean)} bps/trade over "
                f"{len(recs)} trades). Is this within its validated out-of-sample drawdown, or "
                "should the pod allocator cut it?"
            )
    n = len(week)
    if n:
        hits = sum(1 for r in week if r.regime_hit)
        if hits / n < MIN_REGIME_HIT_RATE:
            qs.append(
                f"Loop 1 regime hit rate was {_pct(hits, n)} (< {MIN_REGIME_HIT_RATE:.0%}). "
                "Does the radar need re-prompting, or did the week contain unforecastable events?"
            )
    if slip_ratio is not None and slip_ratio > MAX_SLIPPAGE_RATIO:
        qs.append(
            f"Realized slippage ran {slip_ratio:.2f}x modeled (> {MAX_SLIPPAGE_RATIO:.2f}x). "
            "Is the slippage model stale, or is the shadow book admitting touch fills as trade-throughs?"
        )
    if not qs:
        lines += ["None auto-generated this week; all desk thresholds were met.", ""]
    else:
        lines += [f"{i}. {q}" for i, q in enumerate(qs, start=1)]
        lines.append("")
    return lines


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
def generate_weekly_memo(
    records: Iterable[TradeRecord],
    week_ending: date,
    *,
    ledger_path: Path | str = DEFAULT_LEDGER_PATH,
) -> str:
    """Render the memo for the Monday..Sunday week ending on ``week_ending`` (a Sunday).

    ``records`` is the *whole* ledger (needed for the whole-ledger action-item
    counts in section 5); the week's trades are selected by ``closed_at_utc``.
    Output is deterministic: no generation timestamps anywhere.
    """
    window = week_window(week_ending)
    ledger = sorted(records, key=lambda r: (r.closed_at, r.trade_id))
    week = [r for r in ledger if window.contains(r)]

    header = [
        f"# {MEMO_TITLE} — week ending {window.sunday.isoformat()}",
        "",
        f"- Ledger: `{ledger_path}`",
        f"- Window: {window.monday.isoformat()} (Mon) 00:00:00Z to {window.sunday.isoformat()} (Sun) 23:59:59Z, by `closed_at_utc`",
        f"- Rows in ledger: {len(ledger)}; rows in window: {len(week)}",
        "",
        "_Generated from the ledger only (CLAUDE.md Article IV, Loop 4). Nothing here is recollection._",
        "",
    ]
    exec_lines, slip_ratio = _section_execution(week)
    body = (
        _section_glance(week)
        + _section_regime(week)
        + exec_lines
        + _section_grades(week)
        + _section_compounding(week, ledger)
        + _section_questions(week, slip_ratio)
    )
    return "\n".join(header + body).rstrip("\n") + "\n"


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m memory.weekly_memo",
                                     description="Generate the Sunday Weekly Desk Memo from the trade ledger.")
    parser.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER_PATH, help="path to trade_ledger.jsonl")
    parser.add_argument("--week-ending", required=True, type=date.fromisoformat,
                        help="the Sunday the week ends on, YYYY-MM-DD")
    parser.add_argument("--out", type=Path, default=None,
                        help="write the memo here (directories are created); default: stdout")
    args = parser.parse_args(argv)

    try:
        records = read_ledger(args.ledger)
    except FileNotFoundError:
        print(f"ERROR: {args.ledger}: no such file", file=sys.stderr)
        return 2
    except LedgerError as exc:
        print(f"ERROR: {args.ledger}: {exc}", file=sys.stderr)
        return 1
    try:
        memo = generate_weekly_memo(records, args.week_ending, ledger_path=args.ledger)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.out is None:
        sys.stdout.write(memo)
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(memo, encoding="utf-8")
        print(f"wrote {args.out} ({len(memo.splitlines())} lines)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
