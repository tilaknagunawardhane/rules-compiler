"""Per-session state, so GATE rules can reason about what already happened.

Hooks are short-lived processes with no memory, so every hook call loads a
small JSON file, updates it, and writes it back atomically.

What we record (from PostToolUse / PostToolUseFailure events):
  * a sequence number for every recorded event
  * the sequence number of the last file edit
  * recent Bash commands and whether they succeeded
  * how many times a Stop was blocked (to prevent infinite loops)
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Mapping

from rulec.ir import Requirement
from rulec.runtime.events import HookEvent
from rulec.runtime.matchers import BASH_WRITE_RE

MAX_COMMANDS = 200
_SAFE_ID = re.compile(r"[^A-Za-z0-9_.-]")


@dataclass
class CommandRun:
    seq: int
    command: str
    success: bool


@dataclass
class SessionState:
    session_id: str = "default"
    seq: int = 0
    last_edit_seq: int = -1        # -1 = no edits yet in this session
    commands: list[CommandRun] = field(default_factory=list)
    stop_blocks: int = 0

    # --- recording ------------------------------------------------------
    def record(self, event: HookEvent) -> None:
        """Update state from a completed (or failed) tool call."""
        if event.event not in ("PostToolUse", "PostToolUseFailure"):
            return
        self.seq += 1
        self.stop_blocks = 0  # the agent did work, so the loop guard starts over
        if event.is_edit:
            self.last_edit_seq = self.seq
        elif event.tool_name == "Bash":
            cmd = event.command or ""
            self.commands.append(CommandRun(self.seq, cmd, command_succeeded(event)))
            self.commands = self.commands[-MAX_COMMANDS:]
            if BASH_WRITE_RE.search(cmd):
                self.last_edit_seq = self.seq

    # --- querying -------------------------------------------------------
    @property
    def has_edits(self) -> bool:
        return self.last_edit_seq >= 0

    def satisfies(self, req: Requirement) -> bool:
        """Has the required command run (and passed) recently enough?

        For `after: last_edit`, a session with no edits has nothing to verify,
        so the requirement is satisfied. Only the most recent matching run
        counts: tests that passed and then failed are not "passing".
        """
        if req.after == "last_edit":
            if not self.has_edits:
                return True
            since = self.last_edit_seq
        else:
            since = -1
        pattern = re.compile(req.command_pattern)
        runs = [c for c in self.commands if c.seq > since and pattern.search(c.command)]
        if not runs:
            return False
        return runs[-1].success or not req.must_succeed

    # --- persistence ----------------------------------------------------
    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SessionState":
        cmds = [CommandRun(**c) for c in data.get("commands", [])]
        return cls(
            session_id=data.get("session_id", "default"),
            seq=data.get("seq", 0),
            last_edit_seq=data.get("last_edit_seq", -1),
            commands=cmds,
            stop_blocks=data.get("stop_blocks", 0),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def command_succeeded(event: HookEvent) -> bool:
    """Best-effort success detection across Claude Code versions."""
    if event.event == "PostToolUseFailure":
        return False
    resp = event.tool_response
    if isinstance(resp, dict):
        for key in ("exit_code", "exitCode", "returncode", "return_code"):
            if isinstance(resp.get(key), int):
                return resp[key] == 0
        if resp.get("interrupted") is True:
            return False
        if resp.get("is_error") is True or resp.get("isError") is True:
            return False
    return True


class StateStore:
    def __init__(self, directory: str | Path):
        self.dir = Path(directory)

    @classmethod
    def for_event(cls, event: HookEvent, env: Mapping[str, str]) -> "StateStore":
        d = env.get("RULEC_STATE_DIR") or Path(event.cwd or ".") / ".rulec" / "state"
        return cls(d)

    def path(self, session_id: str) -> Path:
        return self.dir / f"{_SAFE_ID.sub('_', session_id) or 'default'}.json"

    def load(self, session_id: str) -> SessionState:
        p = self.path(session_id)
        try:
            return SessionState.from_dict(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return SessionState(session_id=session_id)

    def save(self, state: SessionState) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        # atomic write: parallel hook calls never see a half-written file
        fd, tmp = tempfile.mkstemp(dir=self.dir, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(state.to_dict(), f)
            os.replace(tmp, self.path(state.session_id))
        except OSError:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
