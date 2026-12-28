"""Loop 4 — the trade ledger (CLAUDE.md Article IV, "Memory").

Every closed trade gets exactly one post-mortem row in
``memory/trade_ledger.jsonl``: one JSON object per line, **append-only, never
edited**. The Sunday Weekly Desk Memo (``memory/weekly_memo.py``) is generated
from this file and from nothing else — never from recollection.

Three guarantees live here:

1. ``validate_record`` / ``TradeRecord.from_dict`` reject any row that does not
   match the schema exactly (unknown keys, missing keys, bad enum values,
   non-finite floats, ``closed_at_utc`` before ``opened_at_utc``,
   ``size_fraction`` outside ``[0, 1]``). The offending field is named in the
   ``LedgerError``.
2. ``append_record`` refuses a duplicate ``trade_id`` and writes one line with
   ``fsync`` so a crash cannot leave a half-written row. Earlier bytes are
   never touched.
3. ``read_ledger`` fails loudly, naming the 1-based line number of the first
   bad row. A corrupt ledger is a halt, not a warning (Article V: missing or
   malformed telemetry is a failure, not a zero).

Enum values for ``desk_state_at_entry`` are taken from the kernel's
``DeskState`` so the ledger can never drift from the circuit breaker.

CLI::

    python -m memory.ledger validate memory/trade_ledger.jsonl
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from dataclasses import asdict, dataclass, fields
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence

from kernel.circuit_breaker import DeskState

SCHEMA_VERSION = 1
DEFAULT_LEDGER_PATH = Path("memory/trade_ledger.jsonl")

REGIMES: tuple[str, ...] = ("QUIET_TREND", "VOL_EXPANSION", "MEAN_REVERT_CHOP", "MACRO_EVENT_RISK")
SIDES: tuple[str, ...] = ("LONG", "SHORT")
DESK_STATES: tuple[str, ...] = tuple(s.value for s in DeskState)  # GREEN, YELLOW, ORANGE, RED
PROCESS_GRADES: tuple[str, ...] = (
    "PROCESS_OK", "REGIME_MISS", "EXECUTION_MISS", "SIZING_MISS", "RULE_BREACH",
)

# ISO 8601, UTC, explicit trailing "Z", optional fractional seconds.
_ISO_Z = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z$")

# Schema field order. ``to_dict`` and the seed file follow this order exactly.
SCHEMA_FIELDS: tuple[str, ...] = (
    "trade_id",
    "sleeve",
    "opened_at_utc",
    "closed_at_utc",
    "predicted_regime",
    "realized_regime",
    "side",
    "return_bps",
    "expected_slippage_bps",
    "realized_slippage_bps",
    "desk_state_at_entry",
    "size_fraction",
    "process_grade",
    "root_cause",
    "action_item",
    "schema_version",
)

_STRING_FIELDS = ("trade_id", "sleeve", "root_cause", "action_item")
_NON_EMPTY_STRING_FIELDS = ("trade_id", "sleeve")
_TIMESTAMP_FIELDS = ("opened_at_utc", "closed_at_utc")
_FLOAT_FIELDS = ("return_bps", "expected_slippage_bps", "realized_slippage_bps", "size_fraction")
_ENUM_FIELDS: Mapping[str, tuple[str, ...]] = {
    "predicted_regime": REGIMES,
    "realized_regime": REGIMES,
    "side": SIDES,
    "desk_state_at_entry": DESK_STATES,
    "process_grade": PROCESS_GRADES,
}


class LedgerError(ValueError):
    """A schema or integrity violation. Carries the field and/or line involved."""

    def __init__(self, message: str, *, field: str | None = None, line: int | None = None) -> None:
        self.message = message
        self.field = field
        self.line = line
        prefix = ""
        if line is not None:
            prefix += f"line {line}: "
        if field is not None:
            prefix += f"field '{field}': "
        super().__init__(prefix + message)


# --------------------------------------------------------------------------- #
# Parsing helpers
# --------------------------------------------------------------------------- #
def parse_utc(value: str, *, field: str = "timestamp") -> datetime:
    """Strict ISO 8601 ``...Z`` parser; returns an aware UTC datetime."""
    if not isinstance(value, str) or not _ISO_Z.match(value):
        raise LedgerError(
            f"expected ISO 8601 UTC timestamp like 2026-12-22T08:00:00Z, got {value!r}", field=field
        )
    try:
        dt = datetime.strptime(value[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError as exc:
        raise LedgerError(f"invalid calendar time {value!r} ({exc})", field=field) from None
    frac = value[19:-1]
    micros = int(frac[1:].ljust(6, "0")) if frac else 0
    return dt.replace(microsecond=micros, tzinfo=timezone.utc)


def format_utc(dt: datetime) -> str:
    if dt.tzinfo is None:
        raise ValueError("naive datetime; the ledger stores UTC only")
    dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_real_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #
def validate_record(row: Any) -> dict[str, Any]:
    """Validate one ledger row (a plain ``dict``). Returns the same dict.

    Raises ``LedgerError`` naming the offending field on the first violation.
    Checks, in order: object type, unknown keys, missing keys, per-field types,
    enum membership, finite floats, ``size_fraction`` in ``[0, 1]``,
    ``schema_version == 1``, and ``closed_at_utc >= opened_at_utc``.
    """
    if not isinstance(row, dict):
        raise LedgerError(f"row must be a JSON object, got {type(row).__name__}")

    unknown = sorted(set(row) - set(SCHEMA_FIELDS))
    if unknown:
        raise LedgerError(f"unknown key(s) {unknown}; the schema is closed", field=unknown[0])
    missing = [f for f in SCHEMA_FIELDS if f not in row]
    if missing:
        raise LedgerError(f"missing required key(s) {missing}", field=missing[0])

    for name in _STRING_FIELDS:
        if not isinstance(row[name], str):
            raise LedgerError(f"must be a string, got {type(row[name]).__name__}", field=name)
    for name in _NON_EMPTY_STRING_FIELDS:
        if not row[name].strip():
            raise LedgerError("must be a non-empty string", field=name)

    for name, allowed in _ENUM_FIELDS.items():
        if not isinstance(row[name], str) or row[name] not in allowed:
            raise LedgerError(f"must be one of {list(allowed)}, got {row[name]!r}", field=name)

    for name in _FLOAT_FIELDS:
        value = row[name]
        if not _is_real_number(value):
            raise LedgerError(f"must be a number, got {value!r}", field=name)
        if not math.isfinite(value):
            raise LedgerError(f"must be finite, got {value!r}", field=name)
    if not 0.0 <= row["size_fraction"] <= 1.0:
        raise LedgerError(f"must be within [0, 1], got {row['size_fraction']!r}", field="size_fraction")
    for name in ("expected_slippage_bps", "realized_slippage_bps"):
        if row[name] < 0:
            raise LedgerError(f"must be >= 0, got {row[name]!r}", field=name)

    sv = row["schema_version"]
    if not isinstance(sv, int) or isinstance(sv, bool) or sv != SCHEMA_VERSION:
        raise LedgerError(f"must be the integer {SCHEMA_VERSION}, got {sv!r}", field="schema_version")

    opened = parse_utc(row["opened_at_utc"], field="opened_at_utc")
    closed = parse_utc(row["closed_at_utc"], field="closed_at_utc")
    if closed < opened:
        raise LedgerError(
            f"closed_at_utc {row['closed_at_utc']} is before opened_at_utc {row['opened_at_utc']}",
            field="closed_at_utc",
        )
    return row


# --------------------------------------------------------------------------- #
# The record
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class TradeRecord:
    """One post-mortem row. Field order mirrors ``SCHEMA_FIELDS`` exactly."""
    trade_id: str
    sleeve: str
    opened_at_utc: str
    closed_at_utc: str
    predicted_regime: str
    realized_regime: str
    side: str
    return_bps: float
    expected_slippage_bps: float
    realized_slippage_bps: float
    desk_state_at_entry: str
    size_fraction: float
    process_grade: str
    root_cause: str
    action_item: str
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self) -> None:
        validate_record(self.to_dict())

    @classmethod
    def from_dict(cls, row: Mapping[str, Any]) -> "TradeRecord":
        if not isinstance(row, Mapping):
            raise LedgerError(f"row must be a JSON object, got {type(row).__name__}")
        validated = validate_record(dict(row))
        return cls(**{name: validated[name] for name in SCHEMA_FIELDS})

    def to_dict(self) -> dict[str, Any]:
        return {name: getattr(self, name) for name in SCHEMA_FIELDS}

    def to_json_line(self) -> str:
        """Canonical serialisation: schema field order, compact, ASCII-safe, one line."""
        return json.dumps(self.to_dict(), ensure_ascii=True, allow_nan=False)

    # -- derived -----------------------------------------------------------
    @property
    def opened_at(self) -> datetime:
        return parse_utc(self.opened_at_utc, field="opened_at_utc")

    @property
    def closed_at(self) -> datetime:
        return parse_utc(self.closed_at_utc, field="closed_at_utc")

    @property
    def regime_hit(self) -> bool:
        return self.predicted_regime == self.realized_regime

    @property
    def slippage_ratio(self) -> float:
        """realized / expected; ``inf`` when expected is 0 and realized is not."""
        if self.expected_slippage_bps == 0.0:
            return 0.0 if self.realized_slippage_bps == 0.0 else math.inf
        return self.realized_slippage_bps / self.expected_slippage_bps


assert tuple(f.name for f in fields(TradeRecord)) == SCHEMA_FIELDS, "TradeRecord drifted from schema"


# --------------------------------------------------------------------------- #
# File I/O
# --------------------------------------------------------------------------- #
def iter_ledger(path: Path | str) -> Iterator[tuple[int, TradeRecord]]:
    """Yield ``(line_number, record)`` pairs; raise ``LedgerError`` with the line on a bad row.

    Blank lines are skipped. A duplicate ``trade_id`` is a bad row (the later one).
    """
    path = Path(path)
    seen: dict[str, int] = {}
    with path.open("r", encoding="utf-8") as fh:
        for lineno, raw in enumerate(fh, start=1):
            if not raw.strip():
                continue
            try:
                obj = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise LedgerError(f"invalid JSON ({exc.msg} at column {exc.colno})", line=lineno) from None
            try:
                rec = TradeRecord.from_dict(obj)
            except LedgerError as exc:
                raise LedgerError(exc.message, field=exc.field, line=lineno) from None
            if rec.trade_id in seen:
                raise LedgerError(
                    f"duplicate trade_id {rec.trade_id!r} (first seen on line {seen[rec.trade_id]})",
                    field="trade_id", line=lineno,
                )
            seen[rec.trade_id] = lineno
            yield lineno, rec


def read_ledger(path: Path | str) -> list[TradeRecord]:
    """Load the whole ledger, or raise ``LedgerError`` naming the first bad line."""
    return [rec for _, rec in iter_ledger(path)]


def append_record(path: Path | str, record: TradeRecord | Mapping[str, Any]) -> int:
    """Append exactly one row and ``fsync``. Returns the 1-based line number written.

    Refuses a duplicate ``trade_id``. Refuses to append to a ledger that does
    not itself validate (the whole file is re-read first, so a corrupt ledger is
    surfaced before anything new is added). Existing bytes are never modified;
    if the file does not end with a newline one is inserted *before* the new row
    so the previous row stays byte-for-byte intact and remains one line.
    """
    path = Path(path)
    rec = record if isinstance(record, TradeRecord) else TradeRecord.from_dict(record)

    last_lineno = 0
    if path.exists():
        for lineno, existing in iter_ledger(path):
            last_lineno = lineno
            if existing.trade_id == rec.trade_id:
                raise LedgerError(
                    f"duplicate trade_id {rec.trade_id!r} already on line {lineno}; "
                    "the ledger is append-only and rows are never edited",
                    field="trade_id",
                )

    path.parent.mkdir(parents=True, exist_ok=True)
    line = rec.to_json_line().encode("utf-8") + b"\n"
    with path.open("ab") as fh:
        needs_newline = False
        if fh.tell() > 0:
            with path.open("rb") as peek:
                peek.seek(-1, os.SEEK_END)
                needs_newline = peek.read(1) != b"\n"
        if needs_newline:
            fh.write(b"\n")
        fh.write(line)
        fh.flush()
        os.fsync(fh.fileno())

    # Count the line we actually produced (blank lines above were skipped by iter_ledger,
    # so recount physically for an exact answer).
    with path.open("rb") as fh:
        return sum(1 for _ in fh)


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m memory.ledger", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    v = sub.add_parser("validate", help="validate every row of a ledger file")
    v.add_argument("path", type=Path)
    args = parser.parse_args(argv)

    if args.command == "validate":
        try:
            records = read_ledger(args.path)
        except FileNotFoundError:
            print(f"ERROR: {args.path}: no such file", file=sys.stderr)
            return 2
        except LedgerError as exc:
            print(f"INVALID: {args.path}: {exc}", file=sys.stderr)
            return 1
        sleeves = sorted({r.sleeve for r in records})
        print(f"OK: {args.path}: {len(records)} record(s), schema v{SCHEMA_VERSION}, sleeves={sleeves}")
        return 0
    return 2  # pragma: no cover


if __name__ == "__main__":
    sys.exit(main())
