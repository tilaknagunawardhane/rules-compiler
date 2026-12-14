"""Claude Code backend: policy -> hooks in .claude/settings.json.

The generated hooks all call the same runtime (`rulec hook`), which reads
.rulec/policy.yaml. Matchers are narrowed to the tools the policy actually
uses, so the hook process isn't started for tool calls no rule cares about.

Existing settings are preserved: only hook entries previously written by
rulec (identified by RULEC_MARKER in the command) are replaced.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any

from rulec.ir import Policy, RuleKind

RULEC_MARKER = "rulec"
STATE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit", "Bash"}   # needed to record session state


def default_hook_command(portable: bool = False) -> str:
    """`rulec hook` if requested or on PATH, else the current interpreter (works inside a venv)."""
    if portable or shutil.which("rulec"):
        return "rulec hook"
    exe = Path(sys.executable).as_posix()
    return f'"{exe}" -m rulec hook'


def _matcher(tools: set[str] | None) -> str:
    if tools is None:
        return "*"
    return "|".join(sorted(tools))


def _tools_for(policy: Policy, *kinds: RuleKind, stage: str | None = None) -> set[str] | None:
    """Union of tools the given rules trigger on; None means 'any tool'."""
    tools: set[str] = set()
    for r in policy.active(*kinds):
        if stage and r.kind == RuleKind.GATE and r.stage != stage:
            continue
        if r.trigger is None:
            continue
        if not r.trigger.tools or "*" in r.trigger.tools:
            return None
        tools.update(r.trigger.tools)
    return tools


def build_hooks(policy: Policy, command: str) -> dict[str, list[dict[str, Any]]]:
    entry = lambda: [{"type": "command", "command": command}]  # noqa: E731
    hooks: dict[str, list[dict[str, Any]]] = {}

    pre = _tools_for(policy, RuleKind.BLOCK, RuleKind.GATE, stage="pre_tool")
    if pre is None or pre:
        hooks["PreToolUse"] = [{"matcher": _matcher(pre), "hooks": entry()}]

    has_gates = bool(policy.active(RuleKind.GATE))
    post = _tools_for(policy, RuleKind.CHECK)
    if post is not None and has_gates:
        post |= STATE_TOOLS                     # gates need edits and commands recorded
    if post is None or post:
        hooks["PostToolUse"] = [{"matcher": _matcher(post), "hooks": entry()}]

    if any(r.stage == "stop" for r in policy.active(RuleKind.GATE)):
        hooks["Stop"] = [{"hooks": entry()}]
    return hooks


def _is_rulec_group(group: dict[str, Any]) -> bool:
    return any(RULEC_MARKER in str(h.get("command", "")) for h in group.get("hooks", []))


def merge_settings(existing: dict[str, Any], new_hooks: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    settings = json.loads(json.dumps(existing))          # deep copy
    hooks = settings.setdefault("hooks", {})
    for event in list(hooks):
        kept = [g for g in hooks[event] if not _is_rulec_group(g)]
        if kept:
            hooks[event] = kept
        else:
            del hooks[event]
    for event, groups in new_hooks.items():
        hooks.setdefault(event, []).extend(groups)
    if not hooks:
        del settings["hooks"]
    return settings


def write_settings(project_root: str | Path, policy: Policy, command: str | None = None) -> Path:
    path = Path(project_root) / ".claude" / "settings.json"
    existing: dict[str, Any] = {}
    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8") or "{}")
    merged = merge_settings(existing, build_hooks(policy, command or default_hook_command()))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
    return path
