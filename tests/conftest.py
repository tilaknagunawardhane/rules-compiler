from pathlib import Path

import pytest

from rulec.ir import Policy
from rulec.runtime.events import HookEvent

ROOT = Path(__file__).resolve().parents[1]
CWD = "/home/dev/project"


@pytest.fixture
def example_policy() -> Policy:
    return Policy.load(ROOT / "examples" / "policy.example.yaml")


def make_event(event: str = "PreToolUse", tool: str = "Edit", cwd: str = CWD, **tool_input) -> HookEvent:
    return HookEvent.from_payload(
        {
            "hook_event_name": event,
            "session_id": "test-session",
            "cwd": cwd,
            "tool_name": tool,
            "tool_input": tool_input,
        }
    )
