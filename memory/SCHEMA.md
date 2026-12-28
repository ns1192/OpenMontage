# `memory/trade_ledger.jsonl` — post-mortem compounding schema (v1)

Loop 4 of the desk (CLAUDE.md Article IV). One JSON object per line, UTF-8,
**append-only, never edited**. A row is written once, when a trade closes, by
`memory.ledger.append_record`. Corrections are new rows with new `trade_id`s
that reference the old one in `root_cause`; history is never rewritten.

The Sunday Weekly Desk Memo (`memory/weekly_memo.py`) is generated from this
file and from nothing else.

## Fields (exact set; unknown keys are rejected)

| # | Field | Type | Constraint |
| --- | --- | --- | --- |
| 1 | `trade_id` | str | non-empty, unique across the file. Convention: `YYYY-MM-DD-<sleeve abbrev>-<seq>`, e.g. `2026-12-22-vb-014`. |
| 2 | `sleeve` | str | non-empty sleeve name, e.g. `vol_breakout`, `mean_revert`. |
| 3 | `opened_at_utc` | str | ISO 8601 UTC with trailing `Z`: `YYYY-MM-DDTHH:MM:SSZ` (optional fractional seconds). |
| 4 | `closed_at_utc` | str | same format; must be `>= opened_at_utc`. Determines which weekly memo the trade belongs to. |
| 5 | `predicted_regime` | enum | Loop 1 call at entry: `QUIET_TREND`, `VOL_EXPANSION`, `MEAN_REVERT_CHOP`, `MACRO_EVENT_RISK`. |
| 6 | `realized_regime` | enum | same set; what the market actually did over the hold, graded at close. |
| 7 | `side` | enum | `LONG` or `SHORT`. |
| 8 | `return_bps` | float | **net** of fees and slippage, in basis points of notional. Finite. |
| 9 | `expected_slippage_bps` | float | modeled slippage at entry, `>= 0`, finite. |
| 10 | `realized_slippage_bps` | float | realized slippage, `>= 0`, finite. |
| 11 | `desk_state_at_entry` | enum | `CircuitBreaker` state when the order was submitted: `GREEN`, `YELLOW`, `ORANGE`, `RED` (values come from `kernel.circuit_breaker.DeskState`). |
| 12 | `size_fraction` | float | `0 <= x <= 1`. Fraction of the **maximum permitted size** (after the quarter-Kelly cap, the 1% stop-risk cap and the breaker multiplier, Article III) that was actually deployed. `1.0` = full permitted size. |
| 13 | `process_grade` | enum | `PROCESS_OK`, `REGIME_MISS`, `EXECUTION_MISS`, `SIZING_MISS`, `RULE_BREACH` (see below). |
| 14 | `root_cause` | str | one or two sentences. May be empty only when nothing went wrong. |
| 15 | `action_item` | str | a concrete, testable change. Empty string when there is none. Identical text across rows is **intentional**: the memo counts repeats and escalates them. |
| 16 | `schema_version` | int | must be `1`. |

Booleans are never accepted where a number is required. `NaN` and `Infinity`
are rejected (Article V: missing or non-finite telemetry is a failure, not a zero).

## Process grades

Grade the *process*, not the P&L. A losing trade can be `PROCESS_OK`; a winning
trade can be `RULE_BREACH`.

| Grade | Meaning |
| --- | --- |
| `PROCESS_OK` | Regime call, sizing and execution all followed the plan. |
| `REGIME_MISS` | Loop 1 called the wrong regime (`predicted_regime != realized_regime`) and the trade's thesis depended on it. |
| `EXECUTION_MISS` | Fill quality or order handling deviated from the plan (chased, re-quoted, touch counted as trade-through, etc.). |
| `SIZING_MISS` | Size was wrong *within* the rules (stale volatility input, wrong expectancy source, under/over-sized vs the computed cap). |
| `RULE_BREACH` | A constitutional rule was violated (entry during ORANGE/RED, size above quarter-Kelly or 1% stop risk, in-sample sizing, ...). Every breach row is printed in full in the weekly memo. |

## Example row

```json
{"trade_id": "2026-12-22-vb-014", "sleeve": "vol_breakout", "opened_at_utc": "2026-12-22T08:00:00Z", "closed_at_utc": "2026-12-22T20:00:00Z", "predicted_regime": "QUIET_TREND", "realized_regime": "MEAN_REVERT_CHOP", "side": "LONG", "return_bps": -52.3, "expected_slippage_bps": 4.0, "realized_slippage_bps": 11.5, "desk_state_at_entry": "GREEN", "size_fraction": 0.2, "process_grade": "REGIME_MISS", "root_cause": "Entered 3 hours before unscheduled tariff headline spiked 4h realized vol.", "action_item": "Tighten Loop 1 volatility-jump interrupt from 2.0 sigma to 1.5 sigma.", "schema_version": 1}
```

## Tooling

```
python -m memory.ledger validate memory/trade_ledger.jsonl
python -m memory.weekly_memo --ledger memory/trade_ledger.jsonl --week-ending 2026-12-27 [--out reports/weekly/2026-12-27.md]
```

`validate` exits 0 on a clean file, 1 naming the first bad line and field.
`weekly_memo` requires `--week-ending` to be a Sunday and is deterministic for
the same ledger (no generation timestamps).
