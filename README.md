# Regime Desk

A **Self-Adapting Three-Loop Regime Trading Desk** scaffold in Python.
Read [`CLAUDE.md`](CLAUDE.md) first: it is the desk constitution and every
agent and human here is bound by it.

```
Loop 1  radar/regime_radar.py      Claude Opus 5.6 classifies the regime (never trades)
Loop 2  shadow/shadow_book.py      limit-maker shadow book, trade-through fills, pod allocator
Loop 3  kernel/circuit_breaker.py  GREEN / YELLOW / ORANGE / RED + immutable LOCKED_BY_BREAKER
Loop 4  memory/                    append-only post-mortem ledger + Sunday Weekly Desk Memo
Gates   validation/walk_forward.py purged walk-forward, 2x cost stress, < 0.35 correlation gate
Guard   scripts/guard_sandbox.py   PreToolUse hook: exit 2 on .env.live reads / kernel edits
```

## Quick start

```bash
cd regime-desk
pip install -e ".[dev]"      # numpy, pandas, anthropic, pytest
python3 -m pytest            # the suite must be green before anything else
```

Credentials for Loop 1: `ant auth login   # or set ANTHROPIC_API_KEY`
(see `.env.example`). Nothing in this repo reads `.env.live`.

## The two proofs the suite carries

1. **No training bar ever leaks across the embargo gap into a test fold.**
   `tests/test_walk_forward.py` checks, for the defaults and 40 random
   configurations, that the last training index plus the embargo is strictly
   before the first test index, that the three index sets are disjoint, and
   that `embargo_bars=0` raises.
2. **RED trips `state/LOCKED_BY_BREAKER` and refuses GREEN on restart until a
   human deletes the file.** `tests/test_circuit_breaker.py` trips RED, builds a
   fresh `CircuitBreaker` (a restart), feeds it healthy telemetry and gets RED
   until the file is removed. The lock is created with `O_EXCL` and `chmod 0444`;
   there is no `unlock()`.

## What the guard can and cannot do

`scripts/guard_sandbox.py` sees every tool call (empty matcher) and blocks, with
exit 2: any mention of `.env.live` by name, glob, quoting trick, variable or
string concatenation; recursive readers (`grep -r`, `rg`, `tar`, `find`, ...)
pointed at the project root while the secret is present there; any write tool
whose resolved path is the kernel (symlinks and `..` included); and any shell
command that can reach the kernel (by name, glob expansion against the real
tree, `cd kernel`, tree-wide git/patch/extract verbs, or a write to a
variable-named target) unless every segment is a known read-only command.
`tests/test_guard_sandbox.py` holds the regression corpus of bypasses found by
an adversarial review of the first version.

It is still a text filter in front of a shell, so three structural controls back
it up: `.env.live` should not be inside the agent's workspace at all,
`kernel/circuit_breaker.sha256` is checked by the suite and by
`scripts/verify_kernel.py`, and production hosts run `chattr +i` on the kernel.

## Using the hook

`.claude/settings.json` wires `scripts/guard_sandbox.py` as a `PreToolUse` hook
for `Read|Edit|Write|MultiEdit|NotebookEdit|Bash`. Claude Code only honours the
settings file at the **project root**, so when this folder lives inside another
repository, open Claude Code *in this folder* (or move the desk to its own
repository) for the guard to be active.

## Unlocking after RED

1. Read `state/LOCKED_BY_BREAKER` (it records the snapshot and reason).
2. Fix the cause. Write the post-mortem row in `memory/trade_ledger.jsonl`.
3. `rm state/LOCKED_BY_BREAKER`. Only then does `evaluate()` return anything but RED.

## Not here yet

There is deliberately **no exchange connector**. Per the constitution it is
written only after the suite is green and the shadow book has run.
