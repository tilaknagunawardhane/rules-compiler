"""Parse Claude Code hook payloads into a typed, tool-agnostic event."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}


def _to_posix(path: str) -> str:
    return path.replace("\\", "/")


def relativize(path: str, cwd: str | None) -> str:
    """Make a file path relative to the project root, with forward slashes."""
    p = _to_posix(path)
    if cwd:
        root = _to_posix(cwd).rstrip("/") + "/"
        if p.lower().startswith(root.lower()):
            p = p[len(root):]
    if p.startswith("./"):
        p = p[2:]
    return p


@dataclass
class HookEvent:
    event: str                      # PreToolUse | PostToolUse | Stop | ...
    session_id: str = "default"
    cwd: str | None = None
    tool_name: str | None = None
    tool_input: dict[str, Any] = field(default_factory=dict)
    tool_response: Any = None
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> "HookEvent":
        return cls(
            event=payload.get("hook_event_name", ""),
            session_id=payload.get("session_id") or "default",
            cwd=payload.get("cwd") or os.getcwd(),
            tool_name=payload.get("tool_name"),
            tool_input=payload.get("tool_input") or {},
            tool_response=payload.get("tool_response"),
            raw=payload,
        )

    # --- normalized views used by matchers ------------------------------
    @property
    def file_path(self) -> str | None:
        fp = self.tool_input.get("file_path") or self.tool_input.get("notebook_path")
        return relativize(fp, self.cwd) if fp else None

    @property
    def command(self) -> str | None:
        if self.tool_name == "Bash":
            return self.tool_input.get("command")
        return None

    @property
    def written_content(self) -> str:
        """All text the tool call writes into a file."""
        ti = self.tool_input
        parts: list[str] = []
        if "content" in ti:
            parts.append(str(ti["content"]))
        if "new_string" in ti:
            parts.append(str(ti["new_string"]))
        if "new_source" in ti:
            parts.append(str(ti["new_source"]))
        for e in ti.get("edits") or []:
            if isinstance(e, dict) and "new_string" in e:
                parts.append(str(e["new_string"]))
        return "\n".join(parts)

    @property
    def is_edit(self) -> bool:
        return self.tool_name in EDIT_TOOLS
