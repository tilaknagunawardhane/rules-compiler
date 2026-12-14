"""Deterministic matching of a hook event against a rule trigger.

Semantics: values inside one list are OR'ed, different fields are AND'ed.
An empty field means "don't care".
"""

from __future__ import annotations

import re
import shlex
from fnmatch import fnmatchcase
from pathlib import Path

from rulec.ir import Trigger
from rulec.runtime.events import HookEvent, relativize

# Bash commands that look like they modify files. Used so that a path rule
# ("never edit db/migrations") also catches `sed -i db/migrations/x.sql`
# without blocking harmless reads like `cat db/migrations/x.sql`.
BASH_WRITE_RE = re.compile(
    r"(>>?|\bsed\s+-i|\btee\b|\brm\b|\bmv\b|\bcp\b|\btruncate\b|\btouch\b|"
    r"\bchmod\b|\bdd\b|\bperl\s+-p?i|\bgit\s+(checkout|restore|rm|mv)\b|Set-Content|Out-File|Remove-Item)"
)


def glob_match(path: str, pattern: str) -> bool:
    """Case-insensitive glob match on forward-slash paths.

    `dir/` is treated as `dir/**`; a pattern without '/' also matches the
    file's basename (so `*.sql` matches `db/migrations/001.sql`).
    """
    p = path.replace("\\", "/").lower()
    pat = pattern.replace("\\", "/").lower()
    if pat.endswith("/"):
        pat += "**"
    if fnmatchcase(p, pat):
        return True
    if pat.endswith("/**") and p == pat[:-3]:
        return True
    if "/" not in pat and fnmatchcase(p.rsplit("/", 1)[-1], pat):
        return True
    return False


def _command_tokens(command: str) -> list[str]:
    cleaned = re.sub(r"[;&|<>()]", " ", command)
    try:
        tokens = shlex.split(cleaned, posix=True)
    except ValueError:
        tokens = cleaned.split()
    return [t.strip("'\"") for t in tokens if t.strip("'\"")]


def bash_touches_paths(event: HookEvent, globs: list[str]) -> bool:
    cmd = event.command
    if not cmd or not BASH_WRITE_RE.search(cmd):
        return False
    for tok in _command_tokens(cmd):
        rel = relativize(tok, event.cwd)
        if any(glob_match(rel, g) for g in globs):
            return True
    return False


def matches(trigger: Trigger, event: HookEvent) -> bool:
    if trigger.tools and "*" not in trigger.tools and event.tool_name not in trigger.tools:
        return False

    if trigger.path_globs:
        fp = event.file_path
        if fp is not None:
            if not any(glob_match(fp, g) for g in trigger.path_globs):
                return False
            if trigger.existing_files_only and event.event == "PreToolUse":
                if not (Path(event.cwd or ".") / fp).exists():
                    return False      # creating a NEW file in the folder is allowed
        elif event.tool_name == "Bash":
            if not bash_touches_paths(event, trigger.path_globs):
                return False
        else:
            return False

    if trigger.command_patterns:
        cmd = event.command
        if not cmd or not any(re.search(p, cmd) for p in trigger.command_patterns):
            return False

    if trigger.content_patterns:
        content = event.written_content
        if not content or not any(re.search(p, content, re.MULTILINE) for p in trigger.content_patterns):
            return False

    return True
