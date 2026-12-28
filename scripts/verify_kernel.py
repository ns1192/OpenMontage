#!/usr/bin/env python3
"""Verify kernel/circuit_breaker.py against its committed SHA-256.

Run at desk start and in CI. Exit 0 if the hash matches, 1 otherwise.
A human changing the kernel updates kernel/circuit_breaker.sha256 in the same
reviewed PR: ``python3 scripts/verify_kernel.py --write`` (humans only).
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KERNEL = ROOT / "kernel" / "circuit_breaker.py"
HASH_FILE = ROOT / "kernel" / "circuit_breaker.sha256"


def kernel_sha256() -> str:
    return hashlib.sha256(KERNEL.read_bytes()).hexdigest()


def expected_sha256() -> str:
    return HASH_FILE.read_text().split()[0].strip()


def main(argv: list[str]) -> int:
    if "--write" in argv:
        HASH_FILE.write_text(f"{kernel_sha256()}  kernel/circuit_breaker.py\n")
        print(f"wrote {HASH_FILE}")
        return 0
    actual, expected = kernel_sha256(), expected_sha256()
    if actual != expected:
        print(f"KERNEL INTEGRITY FAILURE: {KERNEL}\n  expected {expected}\n  actual   {actual}", file=sys.stderr)
        return 1
    print("kernel/circuit_breaker.py: integrity OK")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
