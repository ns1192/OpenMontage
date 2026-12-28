"""Loop 1 — the Regime Radar (CLAUDE.md Article IV).

Classifies the market environment into **exactly one** of the four desk
regimes using ``claude-opus-5-6`` with prompt caching and low effort. The radar
is a *classifier*, never a trader: by Article I it holds no exchange
credentials and by Article IV it never names trades. Its only outputs are a
``RegimeState`` and the ``state/regime_state.json`` snapshot that downstream
deterministic code (``shadow/``, ``kernel/``) reads.

API shape (authoritative for ``claude-opus-5-6``):

* No ``thinking`` parameter — thinking is always on (adaptive); the only depth
  control is ``output_config.effort``.
* Structured outputs via ``output_config.format`` (``json_schema`` with
  ``additionalProperties: False``), not "return JSON" prose.
* Server-side refusal fallbacks via ``client.beta.messages.create(...,
  betas=["server-side-fallback-2026-07-01"], fallbacks="default")``.
* ``stop_reason`` is checked *before* ``content`` is read.
* Prompt caching is a prefix match: system (stable) -> history (daily) ->
  image -> live telemetry (volatile, last, no ``cache_control``). No wall-clock
  in the system prompt. At most 4 cache breakpoints (we use 2).

The module imports without the ``anthropic`` package; the client is only built
lazily inside ``classify_regime`` when none is injected.
"""
from __future__ import annotations

import base64
import json
import logging
import math
import os
import tempfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

log = logging.getLogger(__name__)

MODEL = "claude-opus-5-6"
MAX_TOKENS = 2048  # ~2x the expected size of the small JSON object
EFFORT = "low"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
DEFAULT_STATE_PATH = Path("state/regime_state.json")

REGIMES: tuple[str, ...] = (
    "QUIET_TREND",
    "VOL_EXPANSION",
    "MEAN_REVERT_CHOP",
    "MACRO_EVENT_RISK",
)

# Kept verbatim in spirit from the first draft; the JSON-shape instructions
# moved into REGIME_SCHEMA (structured outputs), the no-trades rule stays.
SYSTEM_PROMPT = """You are the Regime Radar for an autonomous multi-sleeve trading desk.
Classify the current market into EXACTLY ONE state:
- QUIET_TREND
- VOL_EXPANSION
- MEAN_REVERT_CHOP
- MACRO_EVENT_RISK

Fill every field of the required schema:
- regime: the single state above that best describes the environment.
- confidence: 0.0-1.0.
- vol_percentile_60d: realized volatility percentile over the last 60 days.
- invalidation_trigger: a specific numeric condition that would falsify the call.
- allowed_sleeves: sleeve ids whose validated regime matches this environment.
- rationale: max 2 sentences, data-cited.
Never recommend individual trades or entries. Classify environment only."""

REGIME_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "regime": {"type": "string", "enum": list(REGIMES)},
        "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
        "vol_percentile_60d": {"type": "number"},
        "invalidation_trigger": {"type": "string"},
        "allowed_sleeves": {"type": "array", "items": {"type": "string"}},
        "rationale": {"type": "string"},
    },
    "required": [
        "regime",
        "confidence",
        "vol_percentile_60d",
        "invalidation_trigger",
        "allowed_sleeves",
        "rationale",
    ],
    "additionalProperties": False,
}


class RegimeRadarError(RuntimeError):
    """Raised when the radar cannot produce a trustworthy classification.

    Downstream code treats this like missing telemetry (Article V): a failure,
    never a silent default regime.
    """


@dataclass(frozen=True)
class RegimeState:
    regime: str
    confidence: float
    vol_percentile_60d: float
    invalidation_trigger: str
    allowed_sleeves: tuple[str, ...]
    rationale: str
    timestamp_utc: str
    model: str
    usage: Mapping[str, int | None]

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["allowed_sleeves"] = list(self.allowed_sleeves)
        d["usage"] = dict(self.usage)
        return d


# --------------------------------------------------------------------------- #
# Request construction (pure)
# --------------------------------------------------------------------------- #
def build_request(
    telemetry: Mapping[str, Any],
    chart_png_b64: str,
    history_jsonl: str,
    now_utc: datetime,
) -> dict[str, Any]:
    """Return the kwargs for ``client.beta.messages.create``.

    Cache-prefix order is load-bearing: system (stable, breakpoint) -> 30-day
    history (changes once a day, breakpoint) -> chart image -> live telemetry
    text carrying the timestamp (volatile, LAST, no ``cache_control``).
    """
    if not isinstance(telemetry, Mapping):
        raise ValueError("telemetry must be a mapping")
    if not isinstance(chart_png_b64, str) or not chart_png_b64:
        raise ValueError("chart_png_b64 must be a non-empty base64 string")
    if not isinstance(history_jsonl, str):
        raise ValueError("history_jsonl must be a string")
    if now_utc.tzinfo is None:
        raise ValueError("now_utc must be timezone-aware")

    telemetry_text = (
        f"LIVE TELEMETRY ({now_utc.astimezone(timezone.utc).isoformat()}):\n"
        f"{json.dumps(dict(telemetry), indent=2, sort_keys=True, default=str)}"
    )

    return {
        "model": MODEL,
        "max_tokens": MAX_TOKENS,
        "betas": [FALLBACK_BETA],
        "fallbacks": "default",
        "output_config": {
            "effort": EFFORT,
            "format": {"type": "json_schema", "schema": REGIME_SCHEMA},
        },
        "system": [
            {
                "type": "text",
                "text": SYSTEM_PROMPT,
                "cache_control": {"type": "ephemeral"},
            }
        ],
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": f"30-DAY REGIME HISTORY:\n{history_jsonl}",
                        "cache_control": {"type": "ephemeral"},
                    },
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": "image/png",
                            "data": chart_png_b64,
                        },
                    },
                    {"type": "text", "text": telemetry_text},
                ],
            }
        ],
    }


# --------------------------------------------------------------------------- #
# Response parsing (pure)
# --------------------------------------------------------------------------- #
def _usage_dict(response: Any) -> dict[str, int | None]:
    usage = getattr(response, "usage", None)
    keys = (
        "cache_read_input_tokens",
        "cache_creation_input_tokens",
        "input_tokens",
        "output_tokens",
    )
    return {k: getattr(usage, k, None) for k in keys}


def _validate_payload(payload: Any) -> dict[str, Any]:
    """Defensive validation even though the schema is server-enforced."""
    if not isinstance(payload, dict):
        raise RegimeRadarError(f"radar output is not a JSON object: {type(payload).__name__}")
    missing = [k for k in REGIME_SCHEMA["required"] if k not in payload]
    if missing:
        raise RegimeRadarError(f"radar output missing keys: {missing}")

    regime = payload["regime"]
    if regime not in REGIMES:
        raise RegimeRadarError(f"invalid regime {regime!r}; expected one of {REGIMES}")

    conf = payload["confidence"]
    if isinstance(conf, bool) or not isinstance(conf, (int, float)) or not math.isfinite(conf):
        raise RegimeRadarError(f"confidence must be a finite number, got {conf!r}")
    if not 0.0 <= conf <= 1.0:
        raise RegimeRadarError(f"confidence {conf!r} outside [0, 1]")

    vol = payload["vol_percentile_60d"]
    if isinstance(vol, bool) or not isinstance(vol, (int, float)) or not math.isfinite(vol):
        raise RegimeRadarError(f"vol_percentile_60d must be a finite number, got {vol!r}")

    sleeves = payload["allowed_sleeves"]
    if not isinstance(sleeves, list) or not all(isinstance(s, str) for s in sleeves):
        raise RegimeRadarError(f"allowed_sleeves must be a list of str, got {sleeves!r}")

    for key in ("invalidation_trigger", "rationale"):
        if not isinstance(payload[key], str):
            raise RegimeRadarError(f"{key} must be a string, got {payload[key]!r}")
    return payload


def parse_response(response: Any, *, now_utc: datetime | None = None) -> RegimeState:
    """Turn a Messages API response into a ``RegimeState``.

    ``stop_reason`` is checked first; content is only read at ``end_turn``.
    """
    stop = getattr(response, "stop_reason", None)
    if stop == "refusal":
        details = getattr(response, "stop_details", None)
        if details is not None:
            raise RegimeRadarError(
                "model refused the classification request "
                f"(category={getattr(details, 'category', None)!r}, "
                f"explanation={getattr(details, 'explanation', None)!r})"
            )
        raise RegimeRadarError("model refused the classification request (no stop_details)")
    if stop == "schema_enforcement_failed":
        raise RegimeRadarError(
            "model output never matched REGIME_SCHEMA (schema_enforcement_failed); "
            "response discarded, caller may retry once"
        )
    if stop == "max_tokens":
        raise RegimeRadarError(f"response truncated at max_tokens={MAX_TOKENS}")
    if stop != "end_turn":
        raise RegimeRadarError(f"unexpected stop_reason {stop!r}")

    text_blocks = [b.text for b in getattr(response, "content", []) if getattr(b, "type", None) == "text"]
    if not text_blocks:
        raise RegimeRadarError("response contained no text block")
    try:
        payload = json.loads(text_blocks[-1])
    except json.JSONDecodeError as exc:
        raise RegimeRadarError(f"radar output is not valid JSON: {exc}") from exc

    payload = _validate_payload(payload)
    ts = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
    return RegimeState(
        regime=payload["regime"],
        confidence=float(payload["confidence"]),
        vol_percentile_60d=float(payload["vol_percentile_60d"]),
        invalidation_trigger=payload["invalidation_trigger"],
        allowed_sleeves=tuple(payload["allowed_sleeves"]),
        rationale=payload["rationale"],
        timestamp_utc=ts,
        model=str(getattr(response, "model", MODEL)),
        usage=_usage_dict(response),
    )


# --------------------------------------------------------------------------- #
# Persistence
# --------------------------------------------------------------------------- #
def _write_state_atomic(state: RegimeState, state_path: Path) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=state_path.parent, prefix=".regime_state.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(state.to_dict(), fh, indent=2)
            fh.write("\n")
        os.replace(tmp, state_path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# --------------------------------------------------------------------------- #
# Orchestration
# --------------------------------------------------------------------------- #
_call_count = 0  # process-local; lets us flag a cache miss on a non-first call


def classify_regime(
    telemetry: Mapping[str, Any],
    chart_png_path: Path | str,
    history_jsonl: str,
    *,
    client: Any = None,
    state_path: Path | str = DEFAULT_STATE_PATH,
    now: datetime | None = None,
) -> RegimeState:
    """Run one radar pass: build request -> call model -> parse -> persist.

    ``client`` is any object exposing ``.beta.messages.create``; when ``None``
    the real ``anthropic.Anthropic()`` is built here (lazy import so the module
    loads without the package). The state file is written atomically.
    """
    global _call_count
    now_utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    chart_b64 = base64.standard_b64encode(Path(chart_png_path).read_bytes()).decode("ascii")
    request = build_request(telemetry, chart_b64, history_jsonl, now_utc)

    if client is None:
        import anthropic  # deferred: Article I keeps the SDK out of module scope

        client = anthropic.Anthropic()

    response = client.beta.messages.create(**request)
    state = parse_response(response, now_utc=now_utc)

    _call_count += 1
    cached = state.usage.get("cache_read_input_tokens")
    if _call_count > 1 and cached == 0:
        log.warning(
            "regime radar cache miss on call #%d (cache_read_input_tokens=0, "
            "cache_creation_input_tokens=%s): check prefix stability",
            _call_count, state.usage.get("cache_creation_input_tokens"),
        )

    _write_state_atomic(state, Path(state_path))
    return state
