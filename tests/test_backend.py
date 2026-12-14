import json

from rulec.backends.claude_code import build_hooks, merge_settings, write_settings

CMD = "rulec hook"


def test_hooks_for_example_policy(example_policy):
    hooks = build_hooks(example_policy, CMD)
    assert set(hooks) == {"PreToolUse", "PostToolUse", "Stop"}
    pre = hooks["PreToolUse"][0]["matcher"].split("|")
    assert {"Bash", "Edit", "Write"} <= set(pre)
    post = hooks["PostToolUse"][0]["matcher"].split("|")
    assert {"Bash", "Edit"} <= set(post)           # gates need state recording
    assert "matcher" not in hooks["Stop"][0]
    assert hooks["Stop"][0]["hooks"][0] == {"type": "command", "command": CMD}


def test_no_stop_hook_without_stop_gates(example_policy):
    example_policy.rules = [r for r in example_policy.rules if r.id != "R8"]
    assert "Stop" not in build_hooks(example_policy, CMD)


def test_merge_keeps_user_hooks_and_replaces_old_rulec():
    existing = {
        "permissions": {"allow": ["Bash(ls:*)"]},
        "hooks": {
            "PreToolUse": [
                {"matcher": "Bash", "hooks": [{"type": "command", "command": "my-own-check.sh"}]},
                {"matcher": "*", "hooks": [{"type": "command", "command": "old/path/python -m rulec hook"}]},
            ]
        },
    }
    new = {"PreToolUse": [{"matcher": "Edit", "hooks": [{"type": "command", "command": CMD}]}]}
    merged = merge_settings(existing, new)
    cmds = [h["command"] for g in merged["hooks"]["PreToolUse"] for h in g["hooks"]]
    assert cmds == ["my-own-check.sh", CMD]
    assert merged["permissions"] == existing["permissions"]
    assert existing["hooks"]["PreToolUse"][1]["matcher"] == "*"   # input not mutated


def test_write_settings_is_idempotent(tmp_path, example_policy):
    write_settings(tmp_path, example_policy, CMD)
    write_settings(tmp_path, example_policy, CMD)
    data = json.loads((tmp_path / ".claude" / "settings.json").read_text())
    assert len(data["hooks"]["PreToolUse"]) == 1
