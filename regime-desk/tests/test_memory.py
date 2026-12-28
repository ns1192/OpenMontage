"""Loop 4 — memory: ledger schema, append-only integrity, and the Sunday memo."""
from __future__ import annotations

import json
import math
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from memory import ledger as ledger_mod
from memory import weekly_memo as memo_mod
from memory.ledger import (
    DESK_STATES, PROCESS_GRADES, REGIMES, SCHEMA_FIELDS, LedgerError, TradeRecord,
    append_record, read_ledger, validate_record,
)
from memory.weekly_memo import generate_weekly_memo, week_window

REPO = Path(__file__).resolve().parents[1]
SEED = REPO / "memory" / "trade_ledger.jsonl"
WEEK_ENDING = date(2026, 12, 27)  # a Sunday

USER_POST_MORTEM = {
    "trade_id": "2026-12-22-vb-014",
    "sleeve": "vol_breakout",
    "predicted_regime": "QUIET_TREND",
    "realized_regime": "MEAN_REVERT_CHOP",
    "expected_slippage_bps": 4.0,
    "realized_slippage_bps": 11.5,
    "process_grade": "REGIME_MISS",
    "root_cause": "Entered 3 hours before unscheduled tariff headline spiked 4h realized vol.",
    "action_item": "Tighten Loop 1 volatility-jump interrupt from 2.0 sigma to 1.5 sigma.",
}


def good_row(**overrides) -> dict:
    row = {
        "trade_id": "2026-12-22-vb-099",
        "sleeve": "vol_breakout",
        "opened_at_utc": "2026-12-22T08:00:00Z",
        "closed_at_utc": "2026-12-22T20:00:00Z",
        "predicted_regime": "QUIET_TREND",
        "realized_regime": "QUIET_TREND",
        "side": "LONG",
        "return_bps": 12.5,
        "expected_slippage_bps": 4.0,
        "realized_slippage_bps": 3.5,
        "desk_state_at_entry": "GREEN",
        "size_fraction": 0.2,
        "process_grade": "PROCESS_OK",
        "root_cause": "Followed plan.",
        "action_item": "",
        "schema_version": 1,
    }
    row.update(overrides)
    return row


@pytest.fixture
def seed_records() -> list[TradeRecord]:
    return read_ledger(SEED)


@pytest.fixture
def ledger_copy(tmp_path) -> Path:
    dst = tmp_path / "trade_ledger.jsonl"
    dst.write_bytes(SEED.read_bytes())
    return dst


# --------------------------------------------------------------------------- #
# Seed file
# --------------------------------------------------------------------------- #
def test_seed_validates_and_has_expected_shape(seed_records):
    assert 6 <= len(seed_records) <= 8
    assert {r.sleeve for r in seed_records} == {"vol_breakout", "mean_revert"}
    ids = [r.trade_id for r in seed_records]
    assert len(ids) == len(set(ids))
    window = week_window(WEEK_ENDING)
    assert all(window.contains(r) for r in seed_records)
    for raw in SEED.read_text().splitlines():
        assert list(json.loads(raw).keys()) == list(SCHEMA_FIELDS), "seed rows keep schema field order"


def test_seed_contains_users_post_mortem_verbatim(seed_records):
    rec = next(r for r in seed_records if r.trade_id == USER_POST_MORTEM["trade_id"])
    for k, v in USER_POST_MORTEM.items():
        assert getattr(rec, k) == v, k
    assert rec.schema_version == 1 and rec.side in ("LONG", "SHORT")
    assert rec.return_bps < 0, "a REGIME_MISS with 11.5 bps slippage should not be a winner"


def test_seed_round_trips_through_dict_and_json(seed_records):
    for rec in seed_records:
        assert TradeRecord.from_dict(rec.to_dict()) == rec
        assert TradeRecord.from_dict(json.loads(rec.to_json_line())) == rec
        assert rec.to_json_line().count("\n") == 0


def test_tradrecord_is_frozen(seed_records):
    with pytest.raises(Exception):
        seed_records[0].return_bps = 0.0  # type: ignore[misc]


def test_constructor_validates_too():
    with pytest.raises(LedgerError) as ei:
        TradeRecord(**good_row(side="FLAT"))
    assert ei.value.field == "side"


# --------------------------------------------------------------------------- #
# validate_record: every violation class names its field
# --------------------------------------------------------------------------- #
def test_validate_record_accepts_good_row():
    assert validate_record(good_row()) == good_row()


@pytest.mark.parametrize("mutate,field", [
    (lambda r: r.update(extra_key=1), "extra_key"),                       # unknown key
    (lambda r: r.pop("sleeve"), "sleeve"),                                # missing key
    (lambda r: r.update(predicted_regime="TRENDING"), "predicted_regime"),  # bad enum
    (lambda r: r.update(realized_regime="quiet_trend"), "realized_regime"),  # case matters
    (lambda r: r.update(side="BUY"), "side"),
    (lambda r: r.update(desk_state_at_entry="BLUE"), "desk_state_at_entry"),
    (lambda r: r.update(process_grade="OK"), "process_grade"),
    (lambda r: r.update(return_bps=float("nan")), "return_bps"),          # non-finite
    (lambda r: r.update(expected_slippage_bps=float("inf")), "expected_slippage_bps"),
    (lambda r: r.update(realized_slippage_bps=-float("inf")), "realized_slippage_bps"),
    (lambda r: r.update(return_bps="12.5"), "return_bps"),                # string, not number
    (lambda r: r.update(size_fraction=True), "size_fraction"),            # bool is not a number
    (lambda r: r.update(size_fraction=1.01), "size_fraction"),            # outside [0, 1]
    (lambda r: r.update(size_fraction=-0.01), "size_fraction"),
    (lambda r: r.update(expected_slippage_bps=-1.0), "expected_slippage_bps"),
    (lambda r: r.update(closed_at_utc="2026-12-22T07:59:59Z"), "closed_at_utc"),  # closed < opened
    (lambda r: r.update(opened_at_utc="2026-12-22 08:00:00"), "opened_at_utc"),   # not ISO-Z
    (lambda r: r.update(closed_at_utc="2026-12-22T20:00:00+00:00"), "closed_at_utc"),  # offset, not Z
    (lambda r: r.update(opened_at_utc="2026-13-01T00:00:00Z"), "opened_at_utc"),  # month 13
    (lambda r: r.update(trade_id=""), "trade_id"),
    (lambda r: r.update(trade_id=14), "trade_id"),
    (lambda r: r.update(root_cause=None), "root_cause"),
    (lambda r: r.update(schema_version=2), "schema_version"),
    (lambda r: r.update(schema_version="1"), "schema_version"),
    (lambda r: r.update(schema_version=True), "schema_version"),
])
def test_validate_record_rejects_and_names_field(mutate, field):
    row = good_row()
    mutate(row)
    with pytest.raises(LedgerError) as ei:
        validate_record(row)
    assert ei.value.field == field
    assert f"'{field}'" in str(ei.value)
    assert isinstance(ei.value, ValueError)


def test_validate_record_rejects_non_object():
    with pytest.raises(LedgerError):
        validate_record(["not", "a", "row"])


def test_closed_equal_to_opened_is_allowed():
    validate_record(good_row(closed_at_utc="2026-12-22T08:00:00Z"))


def test_enum_constants_match_kernel():
    from kernel.circuit_breaker import DeskState
    assert DESK_STATES == tuple(s.value for s in DeskState) == ("GREEN", "YELLOW", "ORANGE", "RED")
    assert len(REGIMES) == 4 and len(PROCESS_GRADES) == 5


# --------------------------------------------------------------------------- #
# append_record / read_ledger
# --------------------------------------------------------------------------- #
def test_append_refuses_duplicate_trade_id_and_leaves_file_untouched(ledger_copy):
    before = ledger_copy.read_bytes()
    dup = TradeRecord.from_dict(good_row(trade_id="2026-12-22-vb-014"))
    with pytest.raises(LedgerError) as ei:
        append_record(ledger_copy, dup)
    assert ei.value.field == "trade_id" and "2026-12-22-vb-014" in str(ei.value)
    assert ledger_copy.read_bytes() == before


def test_append_preserves_earlier_lines_byte_for_byte(ledger_copy):
    before = ledger_copy.read_bytes()
    n_before = len(read_ledger(ledger_copy))
    new = TradeRecord.from_dict(good_row(trade_id="2026-12-28-vb-017",
                                         opened_at_utc="2026-12-28T00:00:00Z",
                                         closed_at_utc="2026-12-28T04:00:00Z"))
    lineno = append_record(ledger_copy, new)
    after = ledger_copy.read_bytes()
    assert after.startswith(before), "existing bytes must never change"
    assert after[len(before):] == new.to_json_line().encode() + b"\n"
    assert lineno == n_before + 1
    recs = read_ledger(ledger_copy)
    assert len(recs) == n_before + 1 and recs[-1] == new


def test_append_accepts_plain_dict_and_creates_file(tmp_path):
    path = tmp_path / "nested" / "dir" / "ledger.jsonl"
    assert append_record(path, good_row()) == 1
    assert append_record(path, good_row(trade_id="2026-12-22-vb-100")) == 2
    assert [r.trade_id for r in read_ledger(path)] == ["2026-12-22-vb-099", "2026-12-22-vb-100"]


def test_append_repairs_missing_trailing_newline_without_altering_prior_bytes(tmp_path):
    path = tmp_path / "ledger.jsonl"
    first = TradeRecord.from_dict(good_row()).to_json_line().encode()
    path.write_bytes(first)  # no trailing newline
    append_record(path, good_row(trade_id="2026-12-22-vb-100"))
    data = path.read_bytes()
    assert data.startswith(first)
    assert len(read_ledger(path)) == 2


def test_append_refuses_to_extend_a_corrupt_ledger(tmp_path):
    path = tmp_path / "ledger.jsonl"
    path.write_text(json.dumps(good_row()) + "\n{not json\n")
    with pytest.raises(LedgerError) as ei:
        append_record(path, good_row(trade_id="2026-12-22-vb-100"))
    assert ei.value.line == 2


def test_read_ledger_names_bad_json_line(tmp_path):
    path = tmp_path / "ledger.jsonl"
    lines = [json.dumps(good_row()), json.dumps(good_row(trade_id="b")), "{broken", json.dumps(good_row(trade_id="d"))]
    path.write_text("\n".join(lines) + "\n")
    with pytest.raises(LedgerError) as ei:
        read_ledger(path)
    assert ei.value.line == 3 and "line 3" in str(ei.value)


def test_read_ledger_names_bad_row_line_and_field(tmp_path):
    path = tmp_path / "ledger.jsonl"
    lines = [json.dumps(good_row()), json.dumps(good_row(trade_id="b", side="FLAT"))]
    path.write_text("\n".join(lines) + "\n")
    with pytest.raises(LedgerError) as ei:
        read_ledger(path)
    assert ei.value.line == 2 and ei.value.field == "side"
    assert "line 2" in str(ei.value) and "'side'" in str(ei.value)


def test_read_ledger_names_duplicate_line(tmp_path):
    path = tmp_path / "ledger.jsonl"
    path.write_text(json.dumps(good_row()) + "\n\n" + json.dumps(good_row()) + "\n")
    with pytest.raises(LedgerError) as ei:
        read_ledger(path)
    assert ei.value.line == 3 and ei.value.field == "trade_id"


def test_read_ledger_rejects_non_object_line(tmp_path):
    path = tmp_path / "ledger.jsonl"
    path.write_text("[1, 2, 3]\n")
    with pytest.raises(LedgerError) as ei:
        read_ledger(path)
    assert ei.value.line == 1


def test_ledger_cli_validate(tmp_path):
    ok = subprocess.run([sys.executable, "-m", "memory.ledger", "validate", str(SEED)],
                        cwd=REPO, capture_output=True, text=True)
    assert ok.returncode == 0 and ok.stdout.startswith("OK:"), ok.stderr
    bad = tmp_path / "bad.jsonl"
    bad.write_text(json.dumps(good_row()) + "\nnope\n")
    res = subprocess.run([sys.executable, "-m", "memory.ledger", "validate", str(bad)],
                         cwd=REPO, capture_output=True, text=True)
    assert res.returncode == 1 and "line 2" in res.stderr
    assert ledger_mod.main(["validate", str(tmp_path / "missing.jsonl")]) == 2


# --------------------------------------------------------------------------- #
# Weekly memo
# --------------------------------------------------------------------------- #
def test_week_window_is_monday_to_sunday():
    w = week_window(WEEK_ENDING)
    assert w.monday == date(2026, 12, 21) and w.sunday == WEEK_ENDING
    assert w.start.isoformat() == "2026-12-21T00:00:00+00:00"
    assert w.end_exclusive.isoformat() == "2026-12-28T00:00:00+00:00"


@pytest.mark.parametrize("day", [date(2026, 12, 21), date(2026, 12, 26), date(2026, 12, 28)])
def test_non_sunday_raises(seed_records, day):
    with pytest.raises(ValueError, match="Sunday"):
        generate_weekly_memo(seed_records, day)
    with pytest.raises(ValueError, match="Sunday"):
        week_window(day)


def test_memo_for_seed_week(seed_records):
    memo = generate_weekly_memo(seed_records, WEEK_ENDING, ledger_path="memory/trade_ledger.jsonl")
    n = len(seed_records)
    assert memo.startswith("# Sunday Weekly Desk Memo — week ending 2026-12-27\n")
    assert "`memory/trade_ledger.jsonl`" in memo
    assert f"- Trades closed: **{n}**" in memo
    assert f"rows in window: {n}" in memo
    # The user's action item is carried into the compounding section.
    assert USER_POST_MORTEM["action_item"] in memo
    # Per-sleeve rows in the glance table.
    assert "| mean_revert | 4 |" in memo and "| vol_breakout | 4 |" in memo
    # All six sections, in order.
    heads = ["## 1. Week at a glance", "## 2. Regime accuracy", "## 3. Execution",
             "## 4. Process grades", "## 5. Compounding", "## 6. Open questions"]
    positions = [memo.index(h) for h in heads]
    assert positions == sorted(positions)
    assert "Open questions" in memo


def test_memo_numbers_match_ledger_arithmetic(seed_records):
    memo = generate_weekly_memo(seed_records, WEEK_ENDING)
    n = len(seed_records)
    net = sum(r.return_bps for r in seed_records)
    assert f"**{net:+.1f} bps**" in memo
    hits = sum(1 for r in seed_records if r.return_bps > 0)
    assert f"({hits}/{n})" in memo
    regime_hits = sum(1 for r in seed_records if r.predicted_regime == r.realized_regime)
    assert f"**{regime_hits / n:.0%}** ({regime_hits}/{n})" in memo
    exp = sum(r.expected_slippage_bps for r in seed_records) / n
    real = sum(r.realized_slippage_bps for r in seed_records) / n
    assert f"**{real / exp:.2f}x**" in memo
    blow = [r.trade_id for r in seed_records if r.realized_slippage_bps > 2 * r.expected_slippage_bps]
    assert f"Trades with realized > 2x expected: **{len(blow)}**" in memo
    for tid in blow:
        assert tid in memo
    # Grade counts, all five rows present even if zero.
    for g in PROCESS_GRADES:
        count = sum(1 for r in seed_records if r.process_grade == g)
        assert f"| {g} | {count} |" in memo


def test_memo_lists_rule_breach_rows_in_full(seed_records):
    memo = generate_weekly_memo(seed_records, WEEK_ENDING)
    breaches = [r for r in seed_records if r.process_grade == "RULE_BREACH"]
    assert breaches, "seed should contain a RULE_BREACH for this test to be meaningful"
    for r in breaches:
        assert f"- `{r.trade_id}`" in memo
        for k, v in r.to_dict().items():
            assert json.dumps(v) in memo and f'"{k}"' in memo
        assert r.root_cause in memo


def test_memo_compounding_counts_and_escalates_repeats(seed_records):
    memo = generate_weekly_memo(seed_records, WEEK_ENDING)
    item = USER_POST_MORTEM["action_item"]
    week_count = sum(1 for r in seed_records if r.action_item == item)
    assert week_count >= 2, "seed repeats the vb-014 action item so escalation is exercised"
    assert f"| {item} | {week_count} | {week_count} | REPEAT x{week_count} — escalate |" in memo
    # Empty action items are not listed.
    assert "|  |" not in memo


def test_memo_whole_ledger_count_exceeds_weekly_count_when_history_repeats(seed_records):
    item = USER_POST_MORTEM["action_item"]
    old = TradeRecord.from_dict(good_row(
        trade_id="2026-11-10-vb-001", opened_at_utc="2026-11-10T00:00:00Z",
        closed_at_utc="2026-11-10T08:00:00Z", process_grade="REGIME_MISS",
        predicted_regime="QUIET_TREND", realized_regime="VOL_EXPANSION",
        return_bps=-20.0, root_cause="old", action_item="  " + item + "\n"))  # whitespace-normalised
    memo = generate_weekly_memo([old, *seed_records], WEEK_ENDING)
    week_count = sum(1 for r in seed_records if r.action_item == item)
    assert f"| {item} | {week_count} | {week_count + 1} | REPEAT x{week_count + 1} — escalate |" in memo
    assert "rows in window: 8" in memo and "Rows in ledger: 9" in memo


def test_memo_open_questions_are_auto_generated(seed_records):
    memo = generate_weekly_memo(seed_records, WEEK_ENDING)
    q = memo.split("## 6. Open questions for the human")[1]
    neg = [s for s in {r.sleeve for r in seed_records}
           if sum(r.return_bps for r in seed_records if r.sleeve == s) < 0]
    assert neg, "seed has a negative-expectancy sleeve"
    for s in neg:
        assert f"Sleeve `{s}` had negative weekly expectancy" in q
    exp = sum(r.expected_slippage_bps for r in seed_records)
    real = sum(r.realized_slippage_bps for r in seed_records)
    assert real / exp > 1.5
    assert "Realized slippage ran" in q
    assert "regime hit rate" not in q  # 75% >= 60%


def test_memo_open_questions_regime_threshold():
    rows = [good_row(trade_id=f"t{i}", predicted_regime="QUIET_TREND",
                     realized_regime="VOL_EXPANSION" if i < 3 else "QUIET_TREND",
                     process_grade="REGIME_MISS" if i < 3 else "PROCESS_OK") for i in range(5)]
    memo = generate_weekly_memo([TradeRecord.from_dict(r) for r in rows], WEEK_ENDING)
    assert "Loop 1 regime hit rate was 40% (< 60%)" in memo


def test_memo_all_thresholds_met_says_so():
    rows = [good_row(trade_id=f"t{i}") for i in range(3)]
    memo = generate_weekly_memo([TradeRecord.from_dict(r) for r in rows], WEEK_ENDING)
    assert "None auto-generated this week" in memo
    assert "No RULE_BREACH rows this week." in memo
    assert "No action items were raised this week." in memo


def test_memo_selects_week_by_closed_at_and_ignores_other_weeks(seed_records):
    outside = TradeRecord.from_dict(good_row(trade_id="2026-12-28-vb-001",
                                             opened_at_utc="2026-12-27T20:00:00Z",
                                             closed_at_utc="2026-12-28T00:00:00Z"))  # next Monday 00:00
    memo = generate_weekly_memo([*seed_records, outside], WEEK_ENDING)
    assert f"- Trades closed: **{len(seed_records)}**" in memo
    assert "2026-12-28-vb-001" not in memo
    nxt = generate_weekly_memo([*seed_records, outside], date(2027, 1, 3))
    assert "- Trades closed: **1**" in nxt


def test_memo_empty_week(seed_records):
    memo = generate_weekly_memo(seed_records, date(2026, 12, 13))
    assert "No trades closed this week." in memo
    assert "rows in window: 0" in memo
    assert "## 6. Open questions for the human" in memo


def test_memo_is_deterministic(seed_records):
    a = generate_weekly_memo(seed_records, WEEK_ENDING)
    b = generate_weekly_memo(list(reversed(seed_records)), WEEK_ENDING)
    assert a == b
    assert a.endswith("\n") and not a.endswith("\n\n")


def test_memo_has_no_generation_timestamp(seed_records, monkeypatch):
    """Freeze nothing, call twice across a real sleep boundary and across a faked clock."""
    import time
    a = generate_weekly_memo(seed_records, WEEK_ENDING)
    monkeypatch.setattr(time, "time", lambda: 0.0)
    monkeypatch.setattr(time, "gmtime", lambda *a_: time.struct_time((1970, 1, 1, 0, 0, 0, 3, 1, 0)))
    b = generate_weekly_memo(seed_records, WEEK_ENDING)
    assert a == b


def test_memo_cli_writes_file_and_creates_dirs(tmp_path):
    out = tmp_path / "reports" / "weekly" / "2026-12-27.md"
    rc = memo_mod.main(["--ledger", str(SEED), "--week-ending", "2026-12-27", "--out", str(out)])
    assert rc == 0 and out.exists()
    text = out.read_text(encoding="utf-8")
    assert text == generate_weekly_memo(read_ledger(SEED), WEEK_ENDING, ledger_path=SEED)
    assert text.startswith("# Sunday Weekly Desk Memo")


def test_memo_cli_subprocess_stdout_and_errors(tmp_path):
    res = subprocess.run([sys.executable, "-m", "memory.weekly_memo", "--ledger", str(SEED),
                          "--week-ending", "2026-12-27"], cwd=REPO, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    assert res.stdout.startswith("# Sunday Weekly Desk Memo — week ending 2026-12-27")
    bad_day = subprocess.run([sys.executable, "-m", "memory.weekly_memo", "--ledger", str(SEED),
                              "--week-ending", "2026-12-26"], cwd=REPO, capture_output=True, text=True)
    assert bad_day.returncode == 1 and "Sunday" in bad_day.stderr
    assert memo_mod.main(["--ledger", str(tmp_path / "nope.jsonl"), "--week-ending", "2026-12-27"]) == 2
