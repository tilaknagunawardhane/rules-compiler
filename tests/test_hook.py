import json
import shutil

from rulec.runtime.hook import run_hook
from tests.conftest import ROOT


def _payload(cwd, **kw):
    base = {"hook_event_name": "PreToolUse", "session_id": "s1", "cwd": str(cwd)}
    base.update(kw)
    return json.dumps(base)


def _project(tmp_path):
    (tmp_path / ".rulec").mkdir()
    shutil.copy(ROOT / "examples" / "policy.example.yaml", tmp_path / ".rulec" / "policy.yaml")
    return tmp_path


def test_deny_exits_2_with_message(tmp_path):
    proj = _project(tmp_path)
    res = run_hook(_payload(proj, tool_name="Bash", tool_input={"command": "npm i"}), env={})
    assert res.exit_code == 2
    assert "pnpm" in res.stderr


def test_allow_exits_0(tmp_path):
    proj = _project(tmp_path)
    res = run_hook(_payload(proj, tool_name="Bash", tool_input={"command": "pnpm i"}), env={})
    assert res.exit_code == 0 and res.stderr == ""


def test_events_are_logged(tmp_path):
    proj = _project(tmp_path)
    run_hook(_payload(proj, tool_name="Bash", tool_input={"command": "npm i"}), env={})
    lines = (proj / ".rulec" / "logs" / "events.jsonl").read_text().splitlines()
    rec = json.loads(lines[-1])
    assert rec["action"] == "deny" and rec["violations"] == ["R2"]


def test_no_policy_allows(tmp_path):
    res = run_hook(_payload(tmp_path, tool_name="Bash", tool_input={"command": "npm i"}), env={})
    assert res.exit_code == 0


def test_fail_open_on_bad_input(tmp_path):
    res = run_hook("not json", env={})
    assert res.exit_code == 0 and "internal error" in res.stderr


def test_fail_closed_when_configured():
    res = run_hook("not json", env={"RULEC_FAIL_CLOSED": "1"})
    assert res.exit_code == 2
