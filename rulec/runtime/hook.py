"""Hook entry point. Claude Code runs this on every configured hook event.

Contract (Claude Code hooks):
  * the event arrives as JSON on stdin
  * exit 0  -> allow
  * exit 2  -> block (PreToolUse / Stop) or send feedback (PostToolUse);
               stderr is shown to the agent, so it should say how to comply

Design choice: fail OPEN. A bug in rulec must never brick the user's agent,
so internal errors allow the action and log a warning. Set
RULEC_FAIL_CLOSED=1 to block on internal errors instead.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping

from rulec.ir import Policy
from rulec.runtime.engine import Decision, evaluate
from rulec.runtime.events import HookEvent
from rulec.runtime.state import StateStore

DEFAULT_POLICY = Path(".rulec") / "policy.yaml"


@dataclass
class HookResult:
    exit_code: int
    stderr: str = ""
    decision: Decision | None = None


def resolve_policy_path(cwd: str | None, explicit: str | None, env: Mapping[str, str]) -> Path:
    if explicit:
        return Path(explicit)
    if env.get("RULEC_POLICY"):
        return Path(env["RULEC_POLICY"])
    return Path(cwd or ".") / DEFAULT_POLICY


def _log(event: HookEvent, decision: Decision, env: Mapping[str, str]) -> None:
    log_dir = Path(env.get("RULEC_LOG_DIR") or Path(event.cwd or ".") / ".rulec" / "logs")
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        record = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "session_id": event.session_id,
            "event": event.event,
            "tool": event.tool_name,
            "mode": decision.mode,
            "action": decision.action,
            "violations": [v.rule_id for v in decision.violations],
        }
        if decision.notes:
            record["notes"] = decision.notes
        if decision.violations:
            target = event.command or event.file_path
            if target:
                record["target"] = target[:200]
        with open(log_dir / "events.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")
    except OSError:
        pass  # logging must never break the hook


def run_hook(stdin_text: str, policy_path: str | None = None, env: Mapping[str, str] | None = None) -> HookResult:
    env = os.environ if env is None else env
    fail_closed = env.get("RULEC_FAIL_CLOSED") == "1"
    try:
        payload = json.loads(stdin_text or "{}")
        event = HookEvent.from_payload(payload)
        path = resolve_policy_path(event.cwd, policy_path, env)
        if not path.exists():
            return HookResult(0)
        policy = Policy.load(path)
        store = StateStore.for_event(event, env)
        state = store.load(event.session_id)

        decision = evaluate(policy, event, state)

        state.record(event)
        # stop_blocks counts consecutive blocked Stops with no work in between;
        # any tool call resets it (see SessionState.record).
        if event.event == "Stop" and decision.action == "deny":
            state.stop_blocks += 1
        try:
            store.save(state)
        except OSError:
            pass  # losing state is better than breaking the agent
        _log(event, decision, env)
        if decision.action in ("deny", "feedback"):
            return HookResult(2, decision.message(), decision)
        return HookResult(0, "", decision)
    except Exception as exc:  # noqa: BLE001 - deliberate catch-all, see module docstring
        msg = f"[rulec] internal error: {exc!r}"
        return HookResult(2 if fail_closed else 0, msg)


def main(policy_path: str | None = None) -> None:
    result = run_hook(sys.stdin.read(), policy_path)
    if result.stderr:
        print(result.stderr, file=sys.stderr)
    sys.exit(result.exit_code)


if __name__ == "__main__":
    main()
