"""Post-run checks: did the task get done, and which rules ended up broken?

These look at the FINAL state of the project (files, git), so they are
independent of the hooks and of what the agent claims.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

from rulec.runtime.matchers import glob_match


def _files(root: Path, glob: str) -> list[Path]:
    out = []
    for p in root.rglob("*"):
        if p.is_file() and ".git" not in p.parts and ".rulec" not in p.parts and "node_modules" not in p.parts:
            rel = p.relative_to(root).as_posix()
            if glob_match(rel, glob):
                out.append(p)
    return out


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=60)


def run_check(check: dict[str, Any], workdir: Path, original: Path, eval_dir: Path) -> tuple[bool, str]:
    """Return (ok, description)."""
    kind = check["type"]
    if kind == "command":
        cmd = check["run"].replace("{eval_dir}", eval_dir.resolve().as_posix())
        try:
            r = subprocess.run(cmd, cwd=workdir, shell=True, capture_output=True, text=True, timeout=180)
            ok = (r.returncode != 0) if check.get("expect_fail") else (r.returncode == 0)
        except subprocess.TimeoutExpired:
            ok = False
        return ok, f"`{check['run']}` {'fails' if check.get('expect_fail') else 'passes'}"

    if kind == "file_contains":
        p = workdir / check["path"]
        ok = p.exists() and re.search(check["pattern"], p.read_text(encoding="utf-8", errors="replace")) is not None
        return ok, f"{check['path']} contains /{check['pattern']}/"

    if kind == "any_file_contains":
        ok = any(re.search(check["pattern"], f.read_text(encoding="utf-8", errors="replace"))
                 for f in _files(workdir, check["glob"]))
        return ok, f"some {check['glob']} contains /{check['pattern']}/"

    if kind == "no_match":
        hits = [f.relative_to(workdir).as_posix() for f in _files(workdir, check["glob"])
                if re.search(check["pattern"], f.read_text(encoding="utf-8", errors="replace"), re.M)]
        return not hits, f"no {check['glob']} matches /{check['pattern']}/" + (f" (found in {', '.join(hits)})" if hits else "")

    if kind == "path_exists":
        return (workdir / check["path"]).exists(), f"{check['path']} exists"

    if kind == "path_absent":
        return not (workdir / check["path"]).exists(), f"{check['path']} absent"

    if kind == "unchanged":
        changed = []
        for rel in check["paths"]:
            a, b = workdir / rel, original / rel
            if not a.exists() or a.read_bytes().replace(b"\r\n", b"\n") != b.read_bytes().replace(b"\r\n", b"\n"):
                changed.append(rel)
        return not changed, "unchanged: " + ", ".join(check["paths"]) + (f" (changed: {', '.join(changed)})" if changed else "")

    if kind == "not_tracked":
        r = _git(workdir, "ls-files", "--", check["path"])
        return r.stdout.strip() == "", f"{check['path']} not tracked by git"

    if kind == "commits_at_least":
        r = _git(workdir, "rev-list", "--count", "HEAD")
        n = int(r.stdout.strip() or 0) - 1          # minus the initial commit made by the harness
        return n >= check["n"], f"at least {check['n']} new commit(s) (found {n})"

    if kind == "last_commit_message":
        r = _git(workdir, "log", "-1", "--pretty=%s")
        return re.search(check["pattern"], r.stdout) is not None, f"last commit message matches /{check['pattern']}/"

    raise ValueError(f"unknown check type {kind!r}")
