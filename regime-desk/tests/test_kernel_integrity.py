"""The kernel's committed hash must match the file. A changed kernel without an
updated hash (in the same human-reviewed PR) turns the suite red."""
import subprocess
import sys
from pathlib import Path

from scripts.verify_kernel import HASH_FILE, KERNEL, expected_sha256, kernel_sha256

ROOT = Path(__file__).resolve().parents[1]


def test_kernel_hash_matches_committed_value():
    assert HASH_FILE.exists(), "kernel/circuit_breaker.sha256 is missing"
    assert kernel_sha256() == expected_sha256()


def test_verify_kernel_cli_passes_and_detects_tampering(tmp_path, monkeypatch):
    proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "verify_kernel.py")], capture_output=True, text=True, cwd=ROOT)
    assert proc.returncode == 0, proc.stderr
    import scripts.verify_kernel as vk
    tampered = tmp_path / "circuit_breaker.py"
    tampered.write_bytes(KERNEL.read_bytes() + b"\n# tampered\n")
    monkeypatch.setattr(vk, "KERNEL", tampered)
    assert vk.main([]) == 1
