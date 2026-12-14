"""End-to-end GATE scenarios: full agent sessions driven through run_hook."""

import json
import shutil

from rulec.runtime.hook import run_hook
from tests.conftest import ROOT


class Session:
    """Simulates Claude Code calling the hook during one agent session."""

    def __init__(self, cwd, session_id="s1"):
        self.cwd = str(cwd)
        self.sid = session_id

    def _call(self, event, **kw):
        payload = {"hook_event_name": event, "session_id": self.sid, "cwd": self.cwd, **kw}
        return run_hook(json.dumps(payload), env={})

    def bash(self, cmd, exit_code=0):
        pre = self._call("PreToolUse", tool_name="Bash", tool_input={"command": cmd})
        if pre.exit_code == 2:
            return pre  # blocked: tool never runs, no PostToolUse
        self._call("PostToolUse", tool_name="Bash", tool_input={"command": cmd},
                   tool_response={"stdout": "", "exit_code": exit_code})
        return pre

    def edit(self, path="src/app.ts"):
        ti = {"file_path": f"{self.cwd}/{path}", "old_string": "a", "new_string": "b"}
        pre = self._call("PreToolUse", tool_name="Edit", tool_input=ti)
        if pre.exit_code != 2:
            self._call("PostToolUse", tool_name="Edit", tool_input=ti, tool_response={"success": True})
        return pre

    def stop(self):
        return self._call("Stop", stop_hook_active=False)


def _project(tmp_path):
    (tmp_path / ".rulec").mkdir()
    shutil.copy(ROOT / "examples" / "policy.example.yaml", tmp_path / ".rulec" / "policy.yaml")
    return tmp_path


def test_commit_blocked_until_tests_pass(tmp_path):
    s = Session(_project(tmp_path))
    s.edit()
    r = s.bash("git commit -m 'feat'")
    assert r.exit_code == 2 and "R7" in r.stderr

    s.bash("pnpm test", exit_code=1)                 # failing tests don't unlock
    assert s.bash("git commit -m 'feat'").exit_code == 2

    s.bash("pnpm test", exit_code=0)
    assert s.bash("git commit -m 'feat'").exit_code == 0


def test_new_edit_relocks_commit(tmp_path):
    s = Session(_project(tmp_path))
    s.edit()
    s.bash("pnpm test")
    s.edit("src/other.ts")
    assert s.bash("git commit -m x").exit_code == 2


def test_commit_without_edits_allowed(tmp_path):
    s = Session(_project(tmp_path))
    assert s.bash("git commit --allow-empty -m x").exit_code == 0


def test_stop_blocked_until_tests_pass(tmp_path):
    s = Session(_project(tmp_path))
    s.edit()
    r = s.stop()
    assert r.exit_code == 2 and "R8" in r.stderr
    s.bash("pnpm test")
    assert s.stop().exit_code == 0


def test_stop_loop_guard(tmp_path):
    s = Session(_project(tmp_path))
    s.edit()
    results = [s.stop().exit_code for _ in range(5)]
    assert results == [2, 2, 2, 0, 0]   # max_stop_blocks = 3, then let it go
    log = (tmp_path / ".rulec" / "logs" / "events.jsonl").read_text()
    assert "loop guard" in log


def test_work_resets_loop_guard(tmp_path):
    s = Session(_project(tmp_path))
    s.edit()
    assert [s.stop().exit_code for _ in range(3)] == [2, 2, 2]
    s.edit()                       # agent does more work
    assert s.stop().exit_code == 2  # gate applies again


def test_sessions_are_isolated(tmp_path):
    proj = _project(tmp_path)
    a, b = Session(proj, "A"), Session(proj, "B")
    a.edit()
    b.bash("pnpm test")
    assert a.bash("git commit -m x").exit_code == 2   # B's tests don't count for A


def test_monitor_mode_never_blocks_gates(tmp_path):
    proj = _project(tmp_path)
    pol = proj / ".rulec" / "policy.yaml"
    pol.write_text(pol.read_text().replace("mode: enforce", "mode: monitor"))
    s = Session(proj)
    s.edit()
    assert s.bash("git commit -m x").exit_code == 0
    assert s.stop().exit_code == 0
    records = [json.loads(l) for l in (proj / ".rulec" / "logs" / "events.jsonl").read_text().splitlines()]
    logged = {v for r in records if r["action"] == "log" for v in r["violations"]}
    assert {"R7", "R8"} <= logged
