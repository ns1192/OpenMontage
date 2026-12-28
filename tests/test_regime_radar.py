"""Loop 1 — Regime Radar tests. No network, no ``anthropic`` import: a fake
client object stands in for ``client.beta.messages.create``."""
from __future__ import annotations

import base64
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

import radar.regime_radar as rr
from radar.regime_radar import (
    MAX_TOKENS,
    MODEL,
    REGIME_SCHEMA,
    REGIMES,
    RegimeRadarError,
    RegimeState,
    build_request,
    classify_regime,
    parse_response,
)

NOW = datetime(2026, 12, 28, 14, 30, tzinfo=timezone.utc)
TELEMETRY = {"atr_14_pct": 1.8, "adx_14": 31.2, "vol_percentile_60d": 42.0, "spread_bps": 1.1}
HISTORY = "\n".join(json.dumps({"day": i, "regime": "QUIET_TREND"}) for i in range(30))
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
PNG_B64 = base64.standard_b64encode(PNG_BYTES).decode("ascii")

GOOD_PAYLOAD = {
    "regime": "QUIET_TREND",
    "confidence": 0.78,
    "vol_percentile_60d": 42.0,
    "invalidation_trigger": "4h realized vol > 60th percentile for 3 consecutive bars",
    "allowed_sleeves": ["trend_follow", "carry"],
    "rationale": "ADX 31 with ATR 1.8% and vol percentile 42 indicate an orderly trend.",
}


# --------------------------------------------------------------------------- #
# Fakes
# --------------------------------------------------------------------------- #
def fake_usage(cache_read=1200, cache_creation=0, input_tokens=300, output_tokens=90):
    return SimpleNamespace(
        cache_read_input_tokens=cache_read,
        cache_creation_input_tokens=cache_creation,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
    )


def fake_response(payload=GOOD_PAYLOAD, *, stop_reason="end_turn", stop_details=None,
                  usage=None, content=None):
    if content is None:
        content = [SimpleNamespace(type="text", text=json.dumps(payload))]
    return SimpleNamespace(
        stop_reason=stop_reason,
        stop_details=stop_details,
        content=content,
        usage=usage or fake_usage(),
        model=MODEL,
    )


class FakeClient:
    """Mimics ``anthropic.Anthropic().beta.messages.create``; records kwargs."""

    def __init__(self, response):
        self.calls: list[dict] = []
        self._response = response
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        return self._response


@pytest.fixture
def chart(tmp_path):
    p = tmp_path / "chart.png"
    p.write_bytes(PNG_BYTES)
    return p


@pytest.fixture(autouse=True)
def reset_call_count():
    rr._call_count = 0
    yield
    rr._call_count = 0


# --------------------------------------------------------------------------- #
# Module surface
# --------------------------------------------------------------------------- #
def test_module_imports_without_anthropic_installed():
    assert "anthropic" not in sys.modules, "radar must not import anthropic at module scope"
    assert REGIMES == ("QUIET_TREND", "VOL_EXPANSION", "MEAN_REVERT_CHOP", "MACRO_EVENT_RISK")
    assert "Never recommend individual trades or entries. Classify environment only." in rr.SYSTEM_PROMPT
    assert "datetime" not in rr.SYSTEM_PROMPT and "202" not in rr.SYSTEM_PROMPT


def test_schema_shape():
    assert REGIME_SCHEMA["type"] == "object"
    assert REGIME_SCHEMA["additionalProperties"] is False
    assert set(REGIME_SCHEMA["required"]) == set(REGIME_SCHEMA["properties"]) == {
        "regime", "confidence", "vol_percentile_60d", "invalidation_trigger",
        "allowed_sleeves", "rationale",
    }
    assert REGIME_SCHEMA["properties"]["regime"]["enum"] == list(REGIMES)
    assert REGIME_SCHEMA["properties"]["allowed_sleeves"]["items"] == {"type": "string"}


# --------------------------------------------------------------------------- #
# Request shape
# --------------------------------------------------------------------------- #
def test_build_request_shape():
    req = build_request(TELEMETRY, PNG_B64, HISTORY, NOW)

    assert req["model"] == "claude-opus-5-6"
    assert req["max_tokens"] == MAX_TOKENS == 2048
    assert "thinking" not in req
    for forbidden in ("temperature", "top_p", "top_k", "tool_choice", "tools"):
        assert forbidden not in req

    assert req["output_config"]["effort"] == "low"
    fmt = req["output_config"]["format"]
    assert fmt["type"] == "json_schema"
    assert fmt["schema"]["additionalProperties"] is False
    assert fmt["schema"] is REGIME_SCHEMA or fmt["schema"] == REGIME_SCHEMA

    assert req["betas"] == ["server-side-fallback-2026-07-01"]
    assert req["fallbacks"] == "default"

    # system: stable, cached
    assert isinstance(req["system"], list) and len(req["system"]) == 1
    assert req["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert req["system"][0]["text"] == rr.SYSTEM_PROMPT

    # single user turn, no assistant prefill
    assert [m["role"] for m in req["messages"]] == ["user"]
    blocks = req["messages"][0]["content"]
    assert [b["type"] for b in blocks] == ["text", "image", "text"]

    history_block, image_block, telemetry_block = blocks
    assert history_block["cache_control"] == {"type": "ephemeral"}
    assert HISTORY in history_block["text"]
    assert image_block["source"] == {"type": "base64", "media_type": "image/png", "data": PNG_B64}
    assert "cache_control" not in image_block

    # last block is live telemetry with timestamp and NO cache_control
    assert "cache_control" not in telemetry_block
    assert telemetry_block["text"].startswith("LIVE TELEMETRY (2026-12-28T14:30:00+00:00)")
    assert '"adx_14": 31.2' in telemetry_block["text"]


def test_build_request_cache_breakpoints_at_most_four_and_prefix_stable():
    req = build_request(TELEMETRY, PNG_B64, HISTORY, NOW)
    n = sum("cache_control" in b for b in req["system"])
    n += sum("cache_control" in b for m in req["messages"] for b in m["content"])
    assert 1 <= n <= 4

    later = build_request({**TELEMETRY, "adx_14": 12.0}, PNG_B64, HISTORY,
                          NOW.replace(hour=18))
    # everything before the volatile telemetry block is byte-identical
    assert later["system"] == req["system"]
    assert later["messages"][0]["content"][:2] == req["messages"][0]["content"][:2]
    assert later["messages"][0]["content"][2] != req["messages"][0]["content"][2]


def test_build_request_rejects_bad_inputs():
    with pytest.raises(ValueError):
        build_request(TELEMETRY, "", HISTORY, NOW)
    with pytest.raises(ValueError):
        build_request(TELEMETRY, PNG_B64, HISTORY, datetime(2026, 1, 1))  # naive
    with pytest.raises(ValueError):
        build_request(["not", "a", "mapping"], PNG_B64, HISTORY, NOW)  # type: ignore[arg-type]


# --------------------------------------------------------------------------- #
# Parsing
# --------------------------------------------------------------------------- #
def test_parse_happy_path():
    state = parse_response(fake_response(), now_utc=NOW)
    assert isinstance(state, RegimeState)
    assert state.regime == "QUIET_TREND"
    assert state.confidence == 0.78
    assert state.vol_percentile_60d == 42.0
    assert state.allowed_sleeves == ("trend_follow", "carry")
    assert isinstance(state.allowed_sleeves, tuple)
    assert state.invalidation_trigger.startswith("4h realized vol")
    assert state.timestamp_utc == "2026-12-28T14:30:00+00:00"
    assert state.model == MODEL
    assert state.usage["cache_read_input_tokens"] == 1200
    with pytest.raises(Exception):
        state.regime = "VOL_EXPANSION"  # type: ignore[misc]  # frozen


def test_parse_uses_last_text_block():
    content = [
        SimpleNamespace(type="thinking", thinking=""),
        SimpleNamespace(type="text", text="{not json at all"),
        SimpleNamespace(type="text", text=json.dumps({**GOOD_PAYLOAD, "regime": "VOL_EXPANSION"})),
    ]
    assert parse_response(fake_response(content=content), now_utc=NOW).regime == "VOL_EXPANSION"


def test_parse_refusal_raises_with_category():
    details = SimpleNamespace(type="refusal", category="frontier_llm", explanation="declined")
    with pytest.raises(RegimeRadarError) as exc:
        parse_response(fake_response(stop_reason="refusal", stop_details=details))
    assert "frontier_llm" in str(exc.value) and "declined" in str(exc.value)


def test_parse_refusal_without_details_raises():
    with pytest.raises(RegimeRadarError, match="refused"):
        parse_response(fake_response(stop_reason="refusal", stop_details=None))


def test_parse_schema_enforcement_failed_raises_and_discards():
    # Even with a syntactically valid body, the response is discarded.
    with pytest.raises(RegimeRadarError, match="schema_enforcement_failed"):
        parse_response(fake_response(stop_reason="schema_enforcement_failed"))


def test_parse_max_tokens_raises():
    with pytest.raises(RegimeRadarError, match="max_tokens"):
        parse_response(fake_response(stop_reason="max_tokens"))


def test_parse_unexpected_stop_reason_raises():
    with pytest.raises(RegimeRadarError):
        parse_response(fake_response(stop_reason="tool_use"))


@pytest.mark.parametrize("patch", [
    {"regime": "RISK_ON"},
    {"regime": "quiet_trend"},
    {"confidence": 1.2},
    {"confidence": -0.1},
    {"confidence": "high"},
    {"confidence": float("nan")},
    {"allowed_sleeves": "trend_follow"},
    {"allowed_sleeves": ["ok", 3]},
    {"vol_percentile_60d": "42"},
    {"rationale": None},
])
def test_parse_rejects_invalid_payload(patch):
    bad = {**GOOD_PAYLOAD, **patch}
    text = json.dumps(bad)  # json.dumps(nan) -> "NaN", which json.loads reads back as nan
    content = [SimpleNamespace(type="text", text=text)]
    with pytest.raises(RegimeRadarError):
        parse_response(fake_response(content=content))


def test_parse_rejects_missing_key_and_non_object():
    incomplete = {k: v for k, v in GOOD_PAYLOAD.items() if k != "rationale"}
    with pytest.raises(RegimeRadarError, match="missing"):
        parse_response(fake_response(incomplete))
    with pytest.raises(RegimeRadarError):
        parse_response(fake_response(content=[SimpleNamespace(type="text", text="[1, 2]")]))
    with pytest.raises(RegimeRadarError, match="no text block"):
        parse_response(fake_response(content=[]))


# --------------------------------------------------------------------------- #
# classify_regime: end to end with a fake client
# --------------------------------------------------------------------------- #
def test_classify_regime_writes_state_file_and_returns_state(tmp_path, chart):
    client = FakeClient(fake_response())
    state_path = tmp_path / "state" / "regime_state.json"

    state = classify_regime(TELEMETRY, chart, HISTORY, client=client,
                            state_path=state_path, now=NOW)

    assert state.regime == "QUIET_TREND"
    assert len(client.calls) == 1
    sent = client.calls[0]
    assert sent == build_request(TELEMETRY, PNG_B64, HISTORY, NOW)
    assert "thinking" not in sent and sent["fallbacks"] == "default"

    assert state_path.exists()
    on_disk = json.loads(state_path.read_text())
    assert on_disk["regime"] == "QUIET_TREND"
    assert on_disk["allowed_sleeves"] == ["trend_follow", "carry"]
    assert on_disk["timestamp_utc"] == "2026-12-28T14:30:00+00:00"
    assert on_disk["model"] == MODEL
    assert on_disk["usage"]["cache_read_input_tokens"] == 1200
    assert on_disk == state.to_dict()
    # no temp files left behind
    assert [p.name for p in state_path.parent.iterdir()] == ["regime_state.json"]


def test_classify_regime_records_cache_usage(tmp_path, chart):
    usage = fake_usage(cache_read=0, cache_creation=1500, input_tokens=250, output_tokens=80)
    client = FakeClient(fake_response(usage=usage))
    state = classify_regime(TELEMETRY, chart, HISTORY, client=client,
                            state_path=tmp_path / "s.json", now=NOW)
    assert state.usage == {
        "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 1500,
        "input_tokens": 250,
        "output_tokens": 80,
    }


def test_classify_regime_warns_on_cache_miss_after_first_call(tmp_path, chart, caplog):
    client = FakeClient(fake_response(usage=fake_usage(cache_read=0, cache_creation=1500)))
    with caplog.at_level(logging.WARNING, logger="radar.regime_radar"):
        classify_regime(TELEMETRY, chart, HISTORY, client=client, state_path=tmp_path / "s.json", now=NOW)
        assert not [r for r in caplog.records if "cache miss" in r.getMessage()], "first call may miss"
        classify_regime(TELEMETRY, chart, HISTORY, client=client, state_path=tmp_path / "s.json", now=NOW)
    assert any("cache miss" in r.getMessage() for r in caplog.records)


def test_classify_regime_no_warning_on_cache_hit(tmp_path, chart, caplog):
    client = FakeClient(fake_response(usage=fake_usage(cache_read=1200)))
    with caplog.at_level(logging.WARNING, logger="radar.regime_radar"):
        for _ in range(3):
            classify_regime(TELEMETRY, chart, HISTORY, client=client, state_path=tmp_path / "s.json", now=NOW)
    assert not any("cache miss" in r.getMessage() for r in caplog.records)


def test_classify_regime_refusal_does_not_write_state(tmp_path, chart):
    details = SimpleNamespace(type="refusal", category="cyber", explanation="x")
    client = FakeClient(fake_response(stop_reason="refusal", stop_details=details))
    state_path = tmp_path / "state" / "regime_state.json"
    with pytest.raises(RegimeRadarError, match="cyber"):
        classify_regime(TELEMETRY, chart, HISTORY, client=client, state_path=state_path, now=NOW)
    assert not state_path.exists()


def test_classify_regime_overwrites_previous_state_atomically(tmp_path, chart):
    state_path = tmp_path / "regime_state.json"
    first = FakeClient(fake_response())
    classify_regime(TELEMETRY, chart, HISTORY, client=first, state_path=state_path, now=NOW)
    second = FakeClient(fake_response({**GOOD_PAYLOAD, "regime": "MACRO_EVENT_RISK"}))
    classify_regime(TELEMETRY, chart, HISTORY, client=second, state_path=state_path,
                    now=NOW.replace(hour=15))
    on_disk = json.loads(state_path.read_text())
    assert on_disk["regime"] == "MACRO_EVENT_RISK"
    assert on_disk["timestamp_utc"] == "2026-12-28T15:30:00+00:00"


def test_classify_regime_without_client_requires_anthropic(tmp_path, chart, monkeypatch):
    """With no injected client the module tries to import anthropic lazily;
    in this sandbox that import fails, proving nothing is imported eagerly."""
    monkeypatch.setitem(sys.modules, "anthropic", None)  # force ImportError
    with pytest.raises(ImportError):
        classify_regime(TELEMETRY, chart, HISTORY, state_path=tmp_path / "s.json", now=NOW)
    assert not (tmp_path / "s.json").exists()
