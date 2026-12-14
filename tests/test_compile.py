"""End to end: CLAUDE.md -> rulec compile -> hooks enforce the rules."""

import json
import shutil

from typer.testing import CliRunner

from rulec.cli import app
from rulec.compiler import compile_rules
from rulec.runtime.hook import run_hook
from tests.conftest import ROOT

FIXTURE = ROOT / "tests" / "fixtures" / "CLAUDE.md"
runner = CliRunner()


def _project(tmp_path):
    shutil.copy(FIXTURE, tmp_path / "CLAUDE.md")
    return tmp_path


def _hook(proj, **kw):
    payload = {"hook_event_name": "PreToolUse", "session_id": "s", "cwd": str(proj), **kw}
    return run_hook(json.dumps(payload), env={})


def test_cli_compile_writes_policy_and_settings(tmp_path):
    proj = _project(tmp_path)
    res = runner.invoke(app, ["compile", str(proj / "CLAUDE.md"), "--extractor", "heuristic", "--portable"])
    assert res.exit_code == 0, res.output
    assert "enforced by hooks: 9/12" in res.output
    assert (proj / ".rulec" / "policy.yaml").exists()
    settings = json.loads((proj / ".claude" / "settings.json").read_text())
    assert settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"] == "rulec hook"


def test_compiled_policy_enforces_rules(tmp_path):
    proj = _project(tmp_path)
    runner.invoke(app, ["compile", str(proj / "CLAUDE.md"), "--extractor", "heuristic"])

    assert _hook(proj, tool_name="Bash", tool_input={"command": "npm install"}).exit_code == 2
    assert _hook(proj, tool_name="Bash", tool_input={"command": "pnpm install"}).exit_code == 0
    (proj / "db" / "migrations").mkdir(parents=True)
    (proj / "db" / "migrations" / "001.sql").write_text("create table t();")
    mig = {"file_path": str(proj / "db" / "migrations" / "001.sql"), "content": "x"}
    assert _hook(proj, tool_name="Write", tool_input=mig).exit_code == 2      # existing migration: blocked
    new = {"file_path": str(proj / "db" / "migrations" / "002.sql"), "content": "x"}
    assert _hook(proj, tool_name="Write", tool_input=new).exit_code == 0      # new migration: allowed
    assert _hook(proj, tool_name="Bash", tool_input={"command": "git push --force"}).exit_code == 2
    assert _hook(proj, tool_name="Bash", tool_input={"command": "git add .env"}).exit_code == 2


def test_dry_run_writes_nothing(tmp_path):
    proj = _project(tmp_path)
    res = runner.invoke(app, ["compile", str(proj / "CLAUDE.md"), "--extractor", "heuristic", "--dry-run"])
    assert res.exit_code == 0 and "rules:" in res.output
    assert not (proj / ".rulec").exists() and not (proj / ".claude").exists()


def test_auto_falls_back_when_llm_fails(tmp_path):
    class Broken:
        class beta:
            class messages:
                @staticmethod
                def parse(**kw):
                    raise ConnectionError("no network")

    result = compile_rules(_project(tmp_path) / "CLAUDE.md", extractor="auto", llm_client=Broken())
    assert result.extractor == "heuristic"
    assert result.warnings and "LLM unavailable" in result.warnings[0]


def test_bad_option_rejected(tmp_path):
    res = runner.invoke(app, ["compile", str(_project(tmp_path) / "CLAUDE.md"), "--mode", "strict"])
    assert res.exit_code == 2
