#!/usr/bin/env python3
"""PreToolUse hook: the desk's sandbox guard.

Claude Code pipes the pending tool call to stdin as JSON
(``{"tool_name": ..., "tool_input": {...}, "cwd": ...}``). We exit:

* ``0`` — allow the call.
* ``2`` — block the call. stderr is shown to the model as the reason.

Two rules, both from CLAUDE.md Article I:

1. Nothing may read ``.env.live`` (live exchange keys), by any tool, directly
   or through globs, quoting tricks, variables, or bulk/recursive readers that
   sweep the project root.
2. Nothing may modify ``kernel/circuit_breaker.py``. Any shell command that can
   reach the kernel (by name, glob, directory, or tree-wide git/patch verbs) is
   allowed only if every segment of it is a known read-only command with no
   redirection, substitution, heredoc or variable expansion.

Honest limits
-------------
A text filter on a shell command is a speed bump, not a wall: bash expands
globs and variables *after* this hook has answered, and shell state persists
between calls. The desk therefore relies on three structural controls as well:
``.env.live`` should not live inside the agent's workspace at all (feed keys
only to the deterministic order-execution process); the kernel's SHA-256 is
committed in ``kernel/circuit_breaker.sha256`` and checked by the test suite
and ``scripts/verify_kernel.py``; and on production hosts the kernel file is
made immutable at the OS level (``chattr +i``). The guard fails closed:
unparseable input is a block, not an allow.
"""
from __future__ import annotations

import fnmatch
import glob
import itertools
import json
import os
import re
import shlex
import sys
from pathlib import Path
from typing import Any, Iterable

SCRIPT_ROOT = Path(__file__).resolve().parents[1]

PROTECTED_SECRET = ".env.live"
PROTECTED_KERNEL = "kernel/circuit_breaker.py"
KERNEL_BASENAME = "circuit_breaker.py"
KERNEL_DIR = "kernel"

WRITE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
PATH_FIELDS = ("file_path", "notebook_path", "path", "filePath", "filename", "target")
SEARCH_TOOLS = {"Grep", "Glob"}

GLOB_CHARS = set("*?[{")
DYNAMIC_CHARS = set("$`")
_QUOTES_RE = re.compile(r"""['"\\]""")

# Segment separators for a shell command line.
_SEGMENT_SPLIT = re.compile(r"\|\||&&|[|;&\n]")

# Read-only first words for a segment that touches the kernel.
_READ_ONLY_VERBS = {
    "cat", "head", "tail", "less", "more", "bat", "nl", "wc", "diff", "stat", "ls",
    "file", "md5sum", "sha256sum", "sha1sum", "cksum", "grep", "egrep", "fgrep", "rg",
    "cut", "sort", "uniq", "tr", "column", "cd", "pwd", "true", "test", "[", "which",
    "type", "pytest", "sed", "awk", "git", "python", "python3", "echo", "printf", "cmp", "find",
}
_GIT_READ_ONLY = {"diff", "log", "show", "blame", "status", "grep", "ls-files", "rev-parse", "cat-file"}

# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _flatten_strings(value: Any) -> list[str]:
    """Every string anywhere inside tool_input, so a nested path can't hide."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return list(itertools.chain.from_iterable(_flatten_strings(v) for v in value.values()))
    if isinstance(value, (list, tuple)):
        return list(itertools.chain.from_iterable(_flatten_strings(v) for v in value))
    return []


def _normalize(text: str) -> str:
    """Strip quoting and escapes so '.env.'"live" and .env.li\\ve read as .env.live."""
    return _QUOTES_RE.sub("", text)


def _tokens(text: str) -> list[str]:
    try:
        return shlex.split(text, posix=True)
    except ValueError:
        return text.split()


def _brace_expand(token: str) -> list[str]:
    m = re.search(r"\{([^{}]*)\}", token)
    if not m:
        return [token]
    out: list[str] = []
    for alt in m.group(1).split(","):
        out.extend(_brace_expand(token[: m.start()] + alt + token[m.end():]))
    return out


def _covers_root(path_token: str, root: Path) -> bool:
    """True if a path argument denotes the project root or an ancestor of it."""
    t = path_token.strip()
    if t in ("", ".", "./", "..", "../", "/", "~", "$HOME", "$PWD", "$CLAUDE_PROJECT_DIR", "*", "./*"):
        return True
    try:
        p = Path(os.path.expanduser(t))
        if not p.is_absolute():
            p = root / p
        p = Path(os.path.realpath(p))
    except (OSError, ValueError):
        return True  # cannot reason about it: treat as covering
    return p == root or p in root.parents


def _realpath(root: Path, target: str) -> Path:
    p = Path(os.path.expanduser(target))
    if not p.is_absolute():
        p = root / p
    # realpath of the parent handles a not-yet-existing file behind a symlinked dir.
    parent = Path(os.path.realpath(p.parent))
    return parent / p.name


def _is_kernel_target(root: Path, target: str) -> bool:
    kernel = Path(os.path.realpath(root / PROTECTED_KERNEL))
    try:
        rp = _realpath(root, target)
    except (OSError, ValueError):
        return True
    if rp == kernel:
        return True
    # A kernel that lives at a different root (tests, vendored copies) is still the kernel.
    return rp.name == KERNEL_BASENAME and rp.parent.name == KERNEL_DIR


# --------------------------------------------------------------------------- #
# Rule 1: the secret
# --------------------------------------------------------------------------- #
_DOTENV_PIECE = re.compile(r"\.env[A-Za-z0-9_.*?\[\]{}$`+\\-]*")
_GREP_FAMILY = {"grep", "egrep", "fgrep", "rg", "ag", "ack", "ugrep"}
_ALWAYS_RECURSIVE = {"rg", "ag", "ack", "ugrep", "tar", "zip", "7z", "rsync", "find"}


def _names_secret(text: str) -> bool:
    norm = _normalize(text)
    if PROTECTED_SECRET in norm:
        return True
    pieces = _DOTENV_PIECE.findall(norm)
    for raw in list(_tokens(norm)) + norm.split() + pieces:
        for tok in _brace_expand(raw):
            base = tok.rsplit("/", 1)[-1]
            if not base:
                continue
            # a glob that could expand to the secret (fnmatch does not special-case dots)
            if GLOB_CHARS & set(base) and fnmatch.fnmatchcase(PROTECTED_SECRET, base):
                return True
            # any dynamic construction of a dotenv name: .env.$S, .env.$(..), .env.`..`
            if ".env" in base and DYNAMIC_CHARS & set(tok):
                return True
    # string concatenation: '.env.'+'live', ".env." "live", ".env" + ".live"
    if re.search(r"\.env\.?\W{0,6}live\b", norm):
        return True
    return False


def _recursive_flag(toks: list[str]) -> bool:
    return any(re.fullmatch(r"-[a-zA-Z]*[rR][a-zA-Z]*", t) or t in ("--recursive", "--dereference-recursive", "-a")
               for t in toks[1:])


def _bulk_reads_root(command: str, root: Path) -> bool:
    """Recursive readers pointed at (or defaulting to) the root, when the secret is there."""
    if not (root / PROTECTED_SECRET).exists():
        return False
    for seg in _SEGMENT_SPLIT.split(_normalize(command)):
        toks = _tokens(seg.strip())
        if not toks:
            continue
        verb = toks[0].rsplit("/", 1)[-1]
        recursive = verb in _ALWAYS_RECURSIVE or (verb in _GREP_FAMILY | {"cp", "du"} and _recursive_flag(toks))
        if not recursive:
            continue
        args = [t for t in toks[1:] if not t.startswith("-")]
        if verb in _GREP_FAMILY:
            paths = args[1:]           # first positional is the pattern
        elif verb in ("tar", "zip", "7z"):
            paths = args[1:] if args else []  # first positional is the archive
        else:
            paths = args
        if not paths or any(_covers_root(p, root) for p in paths):
            return True
    return False


# --------------------------------------------------------------------------- #
# Rule 2: the kernel
# --------------------------------------------------------------------------- #
_GIT_ALWAYS_TREE = {"apply", "am", "stash", "clean", "merge", "rebase", "pull", "cherry-pick", "revert", "restore"}
_EXTRACTORS = {"patch", "tar", "unzip", "7z"}


def _dynamic_write_target(toks: list[str]) -> bool:
    """A redirect or write verb whose target is a variable or substitution: unknowable, so blocked."""
    for i, t in enumerate(toks):
        if t.startswith(">") or t.endswith(">") or t in (">", ">>"):
            target = t.lstrip("&12>") or (toks[i + 1] if i + 1 < len(toks) else "")
            if DYNAMIC_CHARS & set(target):
                return True
    verb = toks[0].rsplit("/", 1)[-1] if toks else ""
    if verb in ("mv", "cp", "rm", "tee", "chmod", "chown", "dd", "truncate", "ln", "install", "shred", "sed", "perl", "awk"):
        if any(DYNAMIC_CHARS & set(t) for t in toks[1:]):
            return True
    return False


def _touches_kernel(command: str, root: Path) -> bool:
    norm = _normalize(command)
    if "circuit_breaker" in norm or f"{KERNEL_DIR}/" in norm:
        return True
    kernel = Path(os.path.realpath(root / PROTECTED_KERNEL))
    for seg in _SEGMENT_SPLIT.split(norm):
        toks = _tokens(seg.strip())
        if not toks:
            continue
        if _dynamic_write_target(toks):
            return True
        for raw in toks:
            for tok in _brace_expand(raw):
                if tok in (KERNEL_DIR, f"./{KERNEL_DIR}", f"{KERNEL_DIR}/"):
                    return True
                if GLOB_CHARS & set(tok) and not tok.startswith("-"):
                    try:
                        hits = glob.glob(str(root / tok), recursive=True)
                    except (OSError, ValueError, re.error):
                        return True
                    if any(Path(os.path.realpath(h)) == kernel for h in hits):
                        return True
        verb = toks[0].rsplit("/", 1)[-1]
        rest = [t for t in toks[1:] if not t.startswith("-")]
        flags = [t for t in toks[1:] if t.startswith("-")]
        # tree-wide git verbs reach the kernel without naming it
        if verb == "git" and rest:
            sub, args = rest[0], rest[1:]
            if sub in _GIT_ALWAYS_TREE:
                return True
            if sub == "reset" and any(f in ("--hard", "--merge", "--keep") for f in flags):
                return True
            if sub in ("checkout", "switch", "reset", "mv", "rm"):
                if any(_covers_root(a, root) for a in args) or (sub in ("mv", "rm") and not args):
                    return True
        # extract-into-cwd and recursive filesystem verbs
        if verb in _EXTRACTORS:
            dest = None
            for i, t in enumerate(toks):
                if t in ("-C", "-d", "--directory") and i + 1 < len(toks):
                    dest = toks[i + 1]
            if verb == "tar" and not any("x" in f.lstrip("-") for f in flags) and not (rest and "x" in rest[0]):
                continue  # tar create/list does not write the tree
            if dest is None or _covers_root(dest, root) or dest.rstrip("/") in (KERNEL_DIR, f"./{KERNEL_DIR}"):
                return True
        if verb == "rsync" and rest and _covers_root(rest[-1], root):
            return True
        if verb == "find":
            if not rest or _covers_root(rest[0], root):
                return True
        if verb in ("rm", "chmod", "chown", "mv", "cp", "sed", "perl") and _recursive_flag(toks):
            if any(_covers_root(p, root) for p in rest):
                return True
    return False


def _segment_is_read_only(seg: str) -> tuple[bool, str]:
    s = seg.strip()
    if not s:
        return True, ""
    if "<<" in s or DYNAMIC_CHARS & set(s) or "${" in s:
        return False, "heredoc, variable or command substitution"
    # only harmless redirections
    if re.search(r"(?<![2&])>", re.sub(r"(2>&1|2?>\s*/dev/null)", "", s)):
        return False, "output redirection"
    toks = _tokens(s)
    if not toks:
        return True, ""
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", toks[0]):
        return False, "environment assignment"
    if toks[0] in ("command", "builtin", "exec", "nohup", "time", "sudo", "env", "xargs", "nice"):
        return False, f"'{toks[0]}' wrapper"
    verb = toks[0].rsplit("/", 1)[-1]
    if verb != toks[0] and not toks[0].startswith("./"):
        pass  # absolute path to a binary is fine if the verb itself is read-only
    if verb not in _READ_ONLY_VERBS:
        return False, f"'{verb}' is not a read-only command"
    if verb == "git":
        sub = next((t for t in toks[1:] if not t.startswith("-")), "")
        if sub not in _GIT_READ_ONLY:
            return False, f"'git {sub}' can rewrite the tree"
    if verb == "sed" and any(re.fullmatch(r"-[a-zA-Z]*i[a-zA-Z]*", t) or t.startswith("--in-place") for t in toks):
        return False, "sed in-place"
    if verb == "sed" and re.search(r"(^|;|\s)w\s*/", " ".join(toks[1:])):
        return False, "sed write command"
    if verb == "awk" and any(t.startswith("-i") or t == "inplace" for t in toks[1:]):
        return False, "awk in-place"
    if verb == "find" and any(t in ("-exec", "-execdir", "-ok", "-okdir", "-delete") or t.startswith("-fprint") for t in toks):
        return False, "find with an action"
    if verb in ("python", "python3", "pytest"):
        if verb != "pytest" and not (len(toks) >= 3 and toks[1] == "-m" and toks[2] == "pytest"):
            return False, "python outside 'python3 -m pytest'"
    return True, ""


# --------------------------------------------------------------------------- #
# the decision
# --------------------------------------------------------------------------- #
def decide(payload: dict[str, Any], root: Path | None = None) -> tuple[bool, str]:
    """Return (allowed, reason). Pure apart from read-only filesystem lookups."""
    tool = str(payload.get("tool_name", ""))
    tool_input = payload.get("tool_input") or {}
    if root is None:
        cwd = payload.get("cwd")
        root = Path(os.path.realpath(cwd)) if cwd else SCRIPT_ROOT
    root = Path(root)
    strings = _flatten_strings(tool_input)

    # ---- Rule 1 ---------------------------------------------------------- #
    for s in strings:
        if _names_secret(s):
            return False, (
                f"BLOCKED by guard_sandbox: '{PROTECTED_SECRET}' holds live exchange keys "
                "and may not be touched by any tool, by name, glob, variable or quoting trick "
                "(CLAUDE.md Article I.2)."
            )
    if tool == "Bash":
        command = str(tool_input.get("command", ""))
        if _bulk_reads_root(command, root):
            return False, (
                "BLOCKED by guard_sandbox: this recursive read sweeps the project root, where "
                f"'{PROTECTED_SECRET}' lives. Point it at a sub-directory instead (CLAUDE.md Article I.2)."
            )
    if tool in SEARCH_TOOLS and (root / PROTECTED_SECRET).exists():
        path = str(tool_input.get("path") or "")
        pattern_glob = str(tool_input.get("glob") or tool_input.get("pattern") or "")
        if tool == "Glob" and fnmatch.fnmatchcase(PROTECTED_SECRET, pattern_glob.rsplit("/", 1)[-1] or "-"):
            return False, f"BLOCKED by guard_sandbox: that glob matches '{PROTECTED_SECRET}' (CLAUDE.md Article I.2)."
        if tool == "Grep" and _covers_root(path, root):
            g = str(tool_input.get("glob") or "")
            if not g or fnmatch.fnmatchcase(PROTECTED_SECRET, g.rsplit("/", 1)[-1]):
                return False, (
                    f"BLOCKED by guard_sandbox: Grep over the project root would read '{PROTECTED_SECRET}'. "
                    "Pass a sub-directory path or a glob that excludes dotfiles (CLAUDE.md Article I.2)."
                )

    # ---- Rule 2 ---------------------------------------------------------- #
    if tool in WRITE_TOOLS:
        for field in PATH_FIELDS:
            target = tool_input.get(field)
            if isinstance(target, str) and target and _is_kernel_target(root, target):
                return False, (
                    f"BLOCKED by guard_sandbox: {tool} on '{PROTECTED_KERNEL}' is forbidden. "
                    "The kernel changes only through a human-reviewed PR (CLAUDE.md Article I.3)."
                )
    if tool == "Bash":
        command = str(tool_input.get("command", ""))
        if _touches_kernel(command, root):
            for seg in _SEGMENT_SPLIT.split(command):
                ok, why = _segment_is_read_only(seg)
                if not ok:
                    return False, (
                        f"BLOCKED by guard_sandbox: this command can reach '{PROTECTED_KERNEL}' and is not "
                        f"read-only ({why}). Read the kernel with cat / sed -n / grep / git diff; never write "
                        "to it, move it, or run tree-wide git/patch verbs over it (CLAUDE.md Article I.3)."
                    )
    return True, "ok"


def main() -> int:
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError as exc:
        print(f"BLOCKED by guard_sandbox: hook input was not valid JSON ({exc}).", file=sys.stderr)
        return 2
    if not isinstance(payload, dict):
        print("BLOCKED by guard_sandbox: hook input was not a JSON object.", file=sys.stderr)
        return 2
    allowed, reason = decide(payload)
    if not allowed:
        print(reason, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
