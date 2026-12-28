"""The four isolated subagent specs in ``.claude/agents/`` (CLAUDE.md Article V).

Each spec is a Claude Code subagent markdown file: YAML frontmatter with
``name``, ``description`` and an explicit ``tools`` allowlist, then a system
prompt body. These tests pin the role isolation the constitution demands: the
skeptic is read-only, nobody edits the kernel, nobody reads ``.env.live``, and
every body restates the constitution.

The frontmatter parser below is deliberately tiny (no PyYAML dependency); it
handles ``key: value`` lines, comma-separated tool lists and ``- item`` lists.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
AGENTS_DIR = ROOT / ".claude" / "agents"

EXPECTED_TOOLS: dict[str, frozenset[str]] = {
    "regime-analyst": frozenset({"Read", "Grep", "Glob", "Bash"}),
    "sleeve-engineer": frozenset({"Read", "Edit", "Write", "Bash", "Grep", "Glob"}),
    "red-team-skeptic": frozenset({"Read", "Grep", "Glob", "Bash"}),
    "post-mortem-auditor": frozenset({"Read", "Write", "Bash", "Grep", "Glob"}),
}
AGENT_NAMES = sorted(EXPECTED_TOOLS)

PROCESS_GRADES = ("PROCESS_OK", "REGIME_MISS", "EXECUTION_MISS", "SIZING_MISS", "RULE_BREACH")
REGIMES = ("QUIET_TREND", "VOL_EXPANSION", "MEAN_REVERT_CHOP", "MACRO_EVENT_RISK")


# --------------------------------------------------------------------------- #
# Tiny frontmatter parser
# --------------------------------------------------------------------------- #
def split_frontmatter(text: str) -> tuple[str, str]:
    """Return (frontmatter_block, body). Raises ValueError if the fence is malformed."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("spec must start with a '---' frontmatter fence")
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            return "\n".join(lines[1:i]), "\n".join(lines[i + 1:])
    raise ValueError("frontmatter fence '---' never closed")


def parse_frontmatter(block: str) -> dict[str, object]:
    """Parse ``key: value`` lines; a key with an empty value followed by ``- item``
    lines becomes a list. Scalars are stripped strings. No nesting, no quoting
    rules beyond stripping one pair of matching quotes."""
    out: dict[str, object] = {}
    current_list_key: str | None = None
    for raw in block.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        if raw.lstrip().startswith("- ") and current_list_key is not None:
            out[current_list_key].append(raw.lstrip()[2:].strip())  # type: ignore[union-attr]
            continue
        m = re.match(r"^([A-Za-z_][\w-]*)\s*:\s*(.*)$", raw)
        if not m:
            raise ValueError(f"unparseable frontmatter line: {raw!r}")
        key, value = m.group(1), m.group(2).strip()
        if value == "":
            out[key] = []
            current_list_key = key
            continue
        current_list_key = None
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        out[key] = value
    return out


def tools_as_set(value: object) -> set[str]:
    if isinstance(value, list):
        items = value
    elif isinstance(value, str):
        inner = value.strip()
        if inner.startswith("[") and inner.endswith("]"):
            inner = inner[1:-1]
        items = inner.split(",")
    else:
        raise TypeError(f"tools must be a string or list, got {type(value).__name__}")
    cleaned = {t.strip().strip("'\"") for t in items if t.strip()}
    if not cleaned:
        raise ValueError("tools allowlist is empty")
    return cleaned


def load_spec(name: str) -> tuple[dict[str, object], str]:
    path = AGENTS_DIR / f"{name}.md"
    fm, body = split_frontmatter(path.read_text(encoding="utf-8"))
    return parse_frontmatter(fm), body


# --------------------------------------------------------------------------- #
# Parser self-tests
# --------------------------------------------------------------------------- #
def test_parser_handles_comma_and_list_forms():
    text = "---\nname: x\ndescription: 'one line'\ntools: Read, Grep\n---\nbody"
    fm, body = split_frontmatter(text)
    parsed = parse_frontmatter(fm)
    assert parsed["name"] == "x"
    assert parsed["description"] == "one line"
    assert tools_as_set(parsed["tools"]) == {"Read", "Grep"}
    assert body == "body"

    text2 = "---\nname: y\ntools:\n  - Read\n  - Bash\n---\n"
    parsed2 = parse_frontmatter(split_frontmatter(text2)[0])
    assert tools_as_set(parsed2["tools"]) == {"Read", "Bash"}


@pytest.mark.parametrize("bad", ["no fence\n", "---\nname: x\n", "---\nname x\n---\n"])
def test_parser_rejects_malformed(bad):
    with pytest.raises(ValueError):
        parse_frontmatter(split_frontmatter(bad)[0])


# --------------------------------------------------------------------------- #
# Structural invariants
# --------------------------------------------------------------------------- #
def test_exactly_the_four_specs_exist():
    assert AGENTS_DIR.is_dir()
    found = sorted(p.stem for p in AGENTS_DIR.glob("*.md"))
    assert found == AGENT_NAMES


@pytest.mark.parametrize("name", AGENT_NAMES)
def test_frontmatter_parses_with_required_keys(name):
    fm, body = load_spec(name)
    for key in ("name", "description", "tools"):
        assert key in fm, f"{name}: missing frontmatter key {key!r}"
    assert body.strip(), f"{name}: system prompt body is empty"


@pytest.mark.parametrize("name", AGENT_NAMES)
def test_name_matches_filename_stem(name):
    fm, _ = load_spec(name)
    assert fm["name"] == name


@pytest.mark.parametrize("name", AGENT_NAMES)
def test_description_is_one_nonempty_line(name):
    fm, _ = load_spec(name)
    desc = fm["description"]
    assert isinstance(desc, str) and desc.strip()
    assert "\n" not in desc


@pytest.mark.parametrize("name", AGENT_NAMES)
def test_tools_allowlist_exact(name):
    fm, _ = load_spec(name)
    assert tools_as_set(fm["tools"]) == set(EXPECTED_TOOLS[name])


def test_skeptic_has_no_write_capable_tools():
    fm, _ = load_spec("red-team-skeptic")
    tools = tools_as_set(fm["tools"])
    for forbidden in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        assert forbidden not in tools


def test_analyst_has_no_write_capable_tools():
    fm, _ = load_spec("regime-analyst")
    tools = tools_as_set(fm["tools"])
    for forbidden in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        assert forbidden not in tools


def test_auditor_may_write_but_not_edit():
    """Append-only ledger: Write is allowed (new rows/memos), Edit is not."""
    fm, _ = load_spec("post-mortem-auditor")
    tools = tools_as_set(fm["tools"])
    assert "Write" in tools
    assert "Edit" not in tools


# --------------------------------------------------------------------------- #
# Constitution phrases every spec must carry
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("name", AGENT_NAMES)
def test_every_body_restates_the_constitution(name):
    _, body = load_spec(name)
    assert ".env.live" in body
    assert "kernel/circuit_breaker.py" in body
    assert "never places live orders" in body.lower()
    assert re.search(r"^#+\s*Constitution", body, flags=re.MULTILINE), (
        f"{name}: missing a 'Constitution' section heading"
    )


@pytest.mark.parametrize("name", AGENT_NAMES)
def test_every_body_forbids_kernel_edits_and_secret_reads(name):
    _, body = load_spec(name)
    low = body.lower()
    assert "never modified" in low or "never edit" in low or "never modify" in low
    assert "never read" in low or "never touch" in low


# --------------------------------------------------------------------------- #
# Role-specific invariants
# --------------------------------------------------------------------------- #
def test_regime_analyst_body():
    _, body = load_spec("regime-analyst")
    assert "Never recommend individual trades or entries." in body
    assert "radar/regime_radar.py" in body
    assert "state/regime_state.json" in body
    assert "invalidation" in body.lower()
    assert "diff" in body.lower()
    for regime in REGIMES:
        assert regime in body
    assert "kernel/" in body


def test_sleeve_engineer_body():
    _, body = load_spec("sleeve-engineer")
    low = body.lower()
    assert "validation/walk_forward.py" in body
    assert "purged_walk_forward_splits" in body
    assert "embargo_bars" in body
    assert "label horizon" in low
    assert "cost_stress_test" in body and "2x" in body
    assert "sleeve_correlation_gate" in body and "< 0.35" in body
    assert "0.25x kelly" in low
    assert "1%" in body
    assert "pytest" in low and "before" in low and "after" in low
    assert "in-sample" in low and "never quote" in low


def test_red_team_skeptic_body():
    _, body = load_spec("red-team-skeptic")
    low = body.lower()
    assert "READ-ONLY" in body
    assert "before any sleeve is promoted" in low
    assert "VERDICT" in body
    assert "PROMOTE" in body and "REJECT" in body
    assert re.search(r"VERDICT:\s*PROMOTE\s*\|\s*REJECT", body)
    assert "when unsure, reject" in low or "default" in low and "reject" in low
    for attack in ("leakage", "survivorship", "overfit", "cost", "fill", "correlation", "regime"):
        assert attack in low, f"skeptic checklist missing attack: {attack}"
    assert "trade" in low and "through" in low
    assert "numbered" in low or re.search(r"^\s*1\.", body, flags=re.MULTILINE)


def test_post_mortem_auditor_body():
    _, body = load_spec("post-mortem-auditor")
    low = body.lower()
    assert "memory/trade_ledger.jsonl" in body
    assert "memory/SCHEMA.md" in body
    assert "memory/weekly_memo.py" in body
    for field in ("trade_id", "sleeve", "predicted_regime", "realized_regime",
                  "expected_slippage_bps", "realized_slippage_bps", "process_grade",
                  "root_cause", "action_item"):
        assert field in body, f"auditor schema missing field {field}"
    for grade in PROCESS_GRADES:
        assert grade in body
    assert "timestamp" in low
    assert "sunday" in low
    assert "append-only" in low
    assert "process, not outcome" in low
    assert "memory/" in body and "reports/" in body
