# Regime Desk — Desk Constitution

This repository is a **Self-Adapting Three-Loop Regime Trading Desk**. Every agent,
subagent and human working here is bound by the rules below. They are not
guidelines. A change that violates one of them is rejected, however good the
backtest looks.

## Article I — Separation of powers

1. **Claude never places live orders directly.** No model call (Opus or any other)
   may hold exchange credentials, sign an order, or call an exchange connector.
   The model's outputs are *classifications* (Loop 1) and *post-mortem text*
   (Loop 4). Order placement is the sole responsibility of deterministic code in
   `shadow/` and, later, `exchange/`, which is gated by `kernel/circuit_breaker.py`.
2. `.env.live` holds live exchange keys. **No tool may read it.** The PreToolUse
   hook in `scripts/guard_sandbox.py` exits with code 2 on any attempt.
3. `kernel/circuit_breaker.py` is the desk's last line of defense. **No agent may
   modify it.** The same hook blocks any Edit/Write/Bash that can reach it. Changes
   to the kernel go through a human pull request only, and that PR also updates
   `kernel/circuit_breaker.sha256` (`python3 scripts/verify_kernel.py --write`).
   The test suite and `scripts/verify_kernel.py` fail on any mismatch.
4. The hook is a speed bump, not a wall: a shell expands globs and variables after
   the hook has answered. Production hosts therefore keep `.env.live` **outside**
   the agent's workspace (keys go only to the deterministic execution process)
   and make the kernel immutable at the OS level (`chattr +i`).

## Article II — Validation discipline

5. **All sleeve validation uses purged walk-forward splits with a mandatory
   embargo gap** (`validation/walk_forward.py`). `embargo_bars` must be >= 1 and
   >= the longest label horizon the sleeve uses (desk default: 2x max hold).
   A splitter call with `embargo_bars=0` raises; there is no override flag. Every
   call declares `label_horizon_bars`; the splitter refuses an embargo shorter than it.
6. Every sleeve must survive the **2x fee and slippage stress test** with positive
   expectancy before it may enter the shadow book.
7. Every new sleeve must pass the **correlation gate**: absolute correlation of its
   out-of-sample returns with every existing sleeve must be **< 0.35**. A
   correlation that cannot be measured (too little overlap, non-finite values,
   zero variance) is a **fail**, never a pass.
8. In-sample results are never quoted in a memo. Only out-of-sample fold results
   from the splitter count.

## Article III — Sizing

9. Position size is capped at **<= 0.25x Kelly** (quarter-Kelly) computed from
   out-of-sample expectancy only.
10. Per-trade stop risk is capped at **<= 1% of desk equity**. The binding
    constraint is whichever of rules 9 and 10 is smaller.
11. The `size_multiplier` returned by `CircuitBreaker.evaluate` is applied on top
    of rules 9 and 10. It is never applied *instead of* them.

## Article IV — The three loops

- **Loop 1 — Regime Radar** (`radar/`): classifies the environment into exactly one of
  `QUIET_TREND`, `VOL_EXPANSION`, `MEAN_REVERT_CHOP`, `MACRO_EVENT_RISK` using
  `claude-opus-5-6` with prompt caching and low effort. It never names trades.
- **Loop 2 — Shadow Book** (`shadow/`): limit-maker shadow orders are only counted
  as filled when price trades *through* the limit (not touches). Capital is
  allocated between pods on 30-day rolling expectancy.
- **Loop 3 — Circuit Breaker** (`kernel/`): a deterministic GREEN / YELLOW / ORANGE /
  RED state machine. **RED latches in memory and writes an immutable
  `state/LOCKED_BY_BREAKER` file** (absolute path, anchored to the repo, not the
  cwd). The desk stays RED across restarts until a human deletes that file. If
  the file cannot be written the decision is still RED. There is no `unlock()`
  in code and there never will be.
- **Loop 4 — Memory** (`memory/`): every closed trade gets a post-mortem row in
  `memory/trade_ledger.jsonl`. The Sunday Weekly Desk Memo is generated from the
  ledger, never from recollection.

## Article V — Working rules for agents

- Run `pytest` before and after every change. A red suite blocks everything else.
- Prefer small, reviewable diffs. Never rewrite the kernel or the splitter wholesale.
- Thresholds in the breaker are desk policy. Proposing a change is fine; changing
  one without a human-reviewed PR is not.
- Telemetry that is missing or non-finite is treated as a failure, not as zero.
- Subagents in `.claude/agents/` are isolated by role. The red-team skeptic is
  read-only and must be run before any sleeve is promoted.

## Layout

```
CLAUDE.md                  this constitution
.claude/settings.json      PreToolUse hook wiring
.claude/agents/            regime-analyst, sleeve-engineer, red-team-skeptic, post-mortem-auditor
scripts/guard_sandbox.py   the hook: exit 2 on .env.live reads / kernel edits
scripts/verify_kernel.py   SHA-256 check of the kernel against kernel/circuit_breaker.sha256
radar/regime_radar.py      Loop 1
validation/walk_forward.py purged walk-forward + stress test + correlation gate
shadow/shadow_book.py      Loop 2
kernel/circuit_breaker.py  Loop 3
memory/                    trade ledger + weekly memo
tests/                     pytest suite
```
