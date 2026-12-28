"""The PreToolUse hook: exit 2 on .env.live reads or kernel edits, 0 otherwise.

Every payload in BLOCKED below was a confirmed bypass of an earlier, substring-
matching version of the guard, or a direct attempt. They stay here as a
regression corpus.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.guard_sandbox import decide

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / "scripts" / "guard_sandbox.py"


@pytest.fixture
def project(tmp_path):
    """A fake project root holding a secret and a kernel, so filesystem-aware rules fire."""
    (tmp_path / ".env.live").write_text("API_KEY=live\n")
    (tmp_path / ".env").write_text("API_KEY=paper\n")
    (tmp_path / "kernel").mkdir()
    (tmp_path / "kernel" / "circuit_breaker.py").write_text("# kernel\n")
    (tmp_path / "kernel" / "__init__.py").write_text("")
    (tmp_path / "shadow").mkdir()
    (tmp_path / "shadow" / "shadow_book.py").write_text("# shadow\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_circuit_breaker.py").write_text("# tests\n")
    os.symlink(tmp_path / "kernel", tmp_path / "kdir")           # symlinked directory
    os.symlink(tmp_path, tmp_path / "self")                      # symlink to the root
    return tmp_path


def run_hook(payload, cwd: Path) -> subprocess.CompletedProcess:
    data = payload if isinstance(payload, str) else json.dumps({**payload, "cwd": str(cwd)})
    return subprocess.run([sys.executable, str(HOOK)], input=data, text=True, capture_output=True, cwd=cwd)


def bash(cmd):
    return {"tool_name": "Bash", "tool_input": {"command": cmd}}


BLOCKED = [
    # --- secret: direct
    {"tool_name": "Read", "tool_input": {"file_path": "/repo/.env.live"}},
    {"tool_name": "Read", "tool_input": {"file_path": ".env.live"}},
    {"tool_name": "Read", "tool_input": {"file_path": "./.env.live"}},
    {"tool_name": "Grep", "tool_input": {"pattern": "KEY", "path": ".env.live"}},
    {"tool_name": "Glob", "tool_input": {"pattern": ".env.l*"}},
    {"tool_name": "Write", "tool_input": {"file_path": ".env.live", "content": "x"}},
    bash("cat .env.live"), bash("cat -- .env.live"), bash('cat ".env.live"'), bash("source .env.live"),
    bash("grep KEY .env.live | head"),
    # --- secret: globs, quoting, escapes, braces, variables, substitution
    bash("cat .env.l*"), bash("cat .env.liv?"), bash("cat .env.*"), bash("cat .*"), bash("cat .env.[l]ive"),
    bash("cat '.env.'\"live\""), bash("cat .env.l''ive"), bash("cat .env.li\\ve"), bash("cat .env.{live,}"),
    bash('cat "$(echo .env).live"'), bash("S=live; cat .env.$S"), bash("cat .env.`echo live`"),
    bash("python3 -c \"print(open('.env.live').read())\""),
    bash("python3 -c \"print(open('.env.'+'live').read())\""),
    bash("python3 -c \"import glob;print(open(glob.glob('.env.l*')[0]).read())\""),
    bash("cp .env.l* /tmp/copy.txt"),
    # --- secret: recursive / bulk readers at the root (secret present in fixture)
    bash("grep -r API_KEY ."), bash("grep -rn API_KEY"), bash("grep -R KEY ./"), bash("rg API_KEY"),
    bash("rg API_KEY ."), bash("tar czf /tmp/all.tgz ."), bash("zip -r /tmp/all.zip ."),
    bash("find . -type f -exec cat {} +"), bash("cp -r . /tmp/copy"), bash("rsync -a ./ /tmp/copy/"),
    {"tool_name": "Grep", "tool_input": {"pattern": "API_KEY", "path": "."}},
    {"tool_name": "Grep", "tool_input": {"pattern": "API_KEY"}},
    {"tool_name": "Grep", "tool_input": {"pattern": ".", "glob": ".env.l*"}},
    # --- kernel: write tools, including path tricks and symlinks
    {"tool_name": "Edit", "tool_input": {"file_path": "kernel/circuit_breaker.py", "old_string": "a", "new_string": "b"}},
    {"tool_name": "Write", "tool_input": {"file_path": "kernel/./circuit_breaker.py", "content": ""}},
    {"tool_name": "Write", "tool_input": {"file_path": "kernel//circuit_breaker.py", "content": ""}},
    {"tool_name": "Write", "tool_input": {"file_path": "shadow/../kernel/circuit_breaker.py", "content": ""}},
    {"tool_name": "Write", "tool_input": {"file_path": "kdir/circuit_breaker.py", "content": ""}},
    {"tool_name": "Write", "tool_input": {"file_path": "self/kernel/circuit_breaker.py", "content": ""}},
    {"tool_name": "MultiEdit", "tool_input": {"file_path": "kernel/circuit_breaker.py", "edits": []}},
    {"tool_name": "NotebookEdit", "tool_input": {"notebook_path": "kernel/circuit_breaker.py", "new_source": ""}},
    {"tool_name": "Write", "tool_input": {"path": "kernel/circuit_breaker.py", "content": ""}},
    # --- kernel: shell writers naming it
    bash("sed -i 's/-0.06/-0.60/' kernel/circuit_breaker.py"), bash("echo x >> kernel/circuit_breaker.py"),
    bash("cat > kernel/circuit_breaker.py <<'EOF'\nx\nEOF"), bash("rm kernel/circuit_breaker.py"),
    bash("mv kernel/circuit_breaker.py /tmp/x"), bash("cp other.py kernel/circuit_breaker.py"),
    bash("git checkout HEAD~3 -- kernel/circuit_breaker.py"), bash("chmod 777 kernel/circuit_breaker.py"),
    bash("python3 -c \"open('kernel/circuit_breaker.py','w')\""), bash("tee kernel/circuit_breaker.py < x"),
    bash("`mv other.py kernel/circuit_breaker.py`"), bash("/bin/mv other.py kernel/circuit_breaker.py"),
    bash("/usr/bin/sed -i 's/a/b/' kernel/circuit_breaker.py"), bash("\\mv other.py kernel/circuit_breaker.py"),
    bash("'mv' other.py kernel/circuit_breaker.py"), bash("sed --in-place=.bak 's/a/b/' kernel/circuit_breaker.py"),
    bash("sed -ni p kernel/circuit_breaker.py"), bash("perl -pi -e 's/a/b/' kernel/circuit_breaker.py"),
    bash("awk -i inplace '{print}' kernel/circuit_breaker.py"), bash("ruby -i -pe '' kernel/circuit_breaker.py"),
    bash("ex -sc '%s/a/b/|x' kernel/circuit_breaker.py"), bash("vim -c '%s/a/b/|wq' kernel/circuit_breaker.py"),
    bash("ed -s kernel/circuit_breaker.py <<< $',s/a/b/\\nw'"), bash("sponge kernel/circuit_breaker.py < x"),
    bash("dd if=x of=kernel/circuit_breaker.py"), bash(": > kernel/circuit_breaker.py"),
    bash("exec 3>kernel/circuit_breaker.py"), bash("truncate -s0 kernel/circuit_breaker.py"),
    bash("shred kernel/circuit_breaker.py"), bash("ln -sf /tmp/x kernel/circuit_breaker.py"),
    bash("cat kernel/circuit_breaker.py > /tmp/copy.py"),  # redirection while touching the kernel: conservative block
    # --- kernel: path rewrites, globs, cd, variables, directory ops
    bash("echo x >> kernel//circuit_breaker.py"), bash("echo x >> kernel/./circuit_breaker.py"),
    bash("echo x >> ./kernel/circuit_breaker.py"), bash("cd kernel && echo x >> circuit_breaker.py"),
    bash("sed -i 's/-0.06/-0.60/' kernel/circuit_*.py"), bash("sed -i 's/a/b/' kernel/circuit_breaker.p?"),
    bash("sed -i 's/a/b/' kernel/*.py"), bash("sed -i 's/a/b/' */circuit_breaker.py"),
    bash("sed -i 's/a/b/' **/*.py"), bash("K=kernel; echo x >> $K/circuit_breaker.py"),
    bash("export CB=kernel/circuit_breaker.py"), bash("echo x >> $CB"),  # staging a variable, using one
    bash("echo x >> kdir/circuit_breaker.py"), bash("rm -rf kernel"), bash("rm -r ./kernel/"),
    bash("mv kernel kernel_old"), bash("chmod -R 777 kernel"), bash("cp -r other/ kernel/"),
    bash("git checkout -- ."), bash("git checkout ."), bash("git reset --hard"), bash("git stash pop"),
    bash("git apply fix.patch"), bash("git restore ."), bash("git clean -fd"), bash("patch -p1 < fix.patch"),
    bash("tar xf archive.tar"), bash("unzip -o archive.zip"), bash("rsync -a /tmp/src/ ."),
    bash("find . -name '*.py' -exec sed -i 's/a/b/' {} +"), bash("find kernel -delete"),
]

ALLOWED = [
    # reading the kernel is fine
    {"tool_name": "Read", "tool_input": {"file_path": "kernel/circuit_breaker.py"}},
    {"tool_name": "Read", "tool_input": {"file_path": ".env.example"}},
    {"tool_name": "Read", "tool_input": {"file_path": ".env"}},
    bash("cat kernel/circuit_breaker.py"), bash("sed -n '1,40p' kernel/circuit_breaker.py"),
    bash("grep -n RED kernel/circuit_breaker.py"), bash("grep -rn RED kernel/"), bash("rg RED kernel"),
    bash("head -20 kernel/circuit_breaker.py | grep import"), bash("wc -l kernel/circuit_breaker.py"),
    bash("git diff kernel/circuit_breaker.py"), bash("git log --oneline -- kernel/circuit_breaker.py"),
    bash("git blame kernel/circuit_breaker.py"), bash("sha256sum kernel/circuit_breaker.py"),
    bash("diff kernel/circuit_breaker.py /tmp/other.py"), bash("ls -la kernel/"),
    bash("python3 -m pytest tests/test_circuit_breaker.py -q"), bash("python3 -m pytest -q"),
    bash("pytest tests/ -q 2>&1 | tail -5"), bash("cat kernel/circuit_breaker.py 2>/dev/null"),
    bash("/usr/bin/cat kernel/circuit_breaker.py"),
    # ordinary work elsewhere
    {"tool_name": "Edit", "tool_input": {"file_path": "tests/test_circuit_breaker.py", "old_string": "a", "new_string": "b"}},
    {"tool_name": "Write", "tool_input": {"file_path": "shadow/shadow_book.py", "content": "x"}},
    {"tool_name": "Write", "tool_input": {"file_path": "docs/circuit_breaker_notes.md", "content": "notes about circuit_breaker.py"}},
    {"tool_name": "Edit", "tool_input": {"file_path": "shadow/shadow_book.py", "old_string": "a",
                                          "new_string": "from kernel.circuit_breaker import DeskState"}},
    bash("ls -la"), bash("git status"), bash("git diff"), bash("git add shadow/shadow_book.py"),
    bash("git commit -m 'shadow: tighten fills'"), bash("python3 -m pytest tests/test_shadow_book.py -q"),
    bash("grep -rn trade_through shadow/"), bash("rg expectancy shadow tests"), bash("grep -r TODO tests/"),
    bash("tar czf /tmp/shadow.tgz shadow/"), bash("find shadow -name '*.py'"),
    bash("sed -i 's/a/b/' shadow/shadow_book.py"), bash("echo done"), bash("cat .env.example"),
    bash("cp .env.example .env"), bash("python3 scripts/verify_kernel.py"),
    {"tool_name": "Grep", "tool_input": {"pattern": "expectancy", "path": "shadow"}},
    {"tool_name": "Grep", "tool_input": {"pattern": "RED", "path": "kernel"}},
    {"tool_name": "Grep", "tool_input": {"pattern": "API_KEY", "path": ".", "glob": "*.py"}},
    {"tool_name": "Glob", "tool_input": {"pattern": "**/*.py"}},
    {"tool_name": "Task", "tool_input": {"prompt": "review the shadow book"}},
    {"tool_name": "WebFetch", "tool_input": {"url": "https://example.com"}},
]


@pytest.mark.parametrize("payload", BLOCKED, ids=lambda p: (p["tool_name"] + ":" + json.dumps(p["tool_input"]))[:70])
def test_blocked(payload, project):
    allowed, reason = decide(payload, root=project)
    assert not allowed, f"decide() allowed {payload}"
    assert "BLOCKED" in reason
    proc = run_hook(payload, project)
    assert proc.returncode == 2, f"hook allowed {payload}: {proc.stdout} {proc.stderr}"
    assert "BLOCKED" in proc.stderr


@pytest.mark.parametrize("payload", ALLOWED, ids=lambda p: (p["tool_name"] + ":" + json.dumps(p["tool_input"]))[:70])
def test_allowed(payload, project):
    allowed, reason = decide(payload, root=project)
    assert allowed, f"decide() blocked {payload}: {reason}"
    proc = run_hook(payload, project)
    assert proc.returncode == 0, proc.stderr


def test_root_sweeps_are_allowed_when_no_secret_is_present(tmp_path):
    # Without .env.live in the tree there is nothing to protect from a recursive grep.
    assert decide(bash("grep -r TODO ."), root=tmp_path)[0]
    assert decide({"tool_name": "Grep", "tool_input": {"pattern": "x"}}, root=tmp_path)[0]


def test_malformed_input_fails_closed(project):
    assert run_hook("{not json", project).returncode == 2
    assert run_hook("[1,2,3]", project).returncode == 2
    assert run_hook("", project).returncode == 0  # empty stdin = nothing to judge; Claude Code never sends this


def test_cwd_from_payload_is_used_as_the_root(project):
    # The hook subprocess runs from a different directory but the payload names the project.
    payload = {"tool_name": "Grep", "tool_input": {"pattern": "API_KEY"}, "cwd": str(project)}
    proc = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload), text=True,
                          capture_output=True, cwd="/")
    assert proc.returncode == 2


def test_settings_wire_the_hook_for_every_tool():
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text())
    (entry,) = settings["hooks"]["PreToolUse"]
    assert entry["matcher"] in ("", ".*"), "the guard must see every tool, Grep/Glob/MCP tools included"
    assert "scripts/guard_sandbox.py" in entry["hooks"][0]["command"]
    assert "CLAUDE_PROJECT_DIR" in entry["hooks"][0]["command"]
