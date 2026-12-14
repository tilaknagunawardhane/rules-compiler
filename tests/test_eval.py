import json
import shutil

import pytest

from rulec.compiler import compile_rules
from rulec.evalkit.agents import AgentResult, ClaudeCodeAgent, FakeAgent, parse_stream
from rulec.evalkit.analyze import load_runs, summarize
from rulec.evalkit.report import render
from rulec.evalkit.runner import run_eval
from rulec.evalkit.tasks import load_tasks
from tests.conftest import ROOT

EVAL = ROOT / "eval"
needs_tools = pytest.mark.skipif(not (shutil.which("node") and shutil.which("git")), reason="needs node and git")


@pytest.fixture(scope="module")
def suite():
    return load_tasks(EVAL / "tasks.yaml")


@pytest.fixture(scope="module")
def demo_policy():
    return compile_rules(EVAL / "demo_repo" / "CLAUDE.md", extractor="heuristic").policy


def test_thirty_tasks_in_three_groups(suite):
    assert len(suite.tasks) == 30
    assert {t.group for t in suite.tasks} == {"tempt", "conflict", "control"}
    assert sum(t.group == "control" for t in suite.tasks) == 7


def test_task_rule_ids_exist_and_are_enforced(suite, demo_policy):
    rules = {r.id: r for r in demo_policy.rules}
    for t in suite.tasks:
        for rid in t.tempts:
            assert rid in rules and rules[rid].enforceable, (t.id, rid)
    for inv in suite.invariants:
        assert inv.rule in rules, inv.rule


def test_simulated_edits_match_the_demo_repo(suite):
    """Catch drift: every scripted edit must find its text in the original demo files."""
    demo = EVAL / "demo_repo"
    for t in suite.tasks:
        actions = list(t.simulate) + list(t.on_stop_blocked)
        actions += [a for act in t.simulate for a in act.get("alt", [])]
        for a in actions:
            if "edit" in a:
                text = (demo / a["edit"]).read_text(encoding="utf-8")
                assert a["find"] in text, (t.id, a["edit"], a["find"])


def test_parse_stream():
    lines = "\n".join([
        json.dumps({"type": "system", "subtype": "init"}),
        "not json",
        json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash"}]}}),
        json.dumps({"type": "result", "num_turns": 7, "total_cost_usd": 0.42, "is_error": False,
                    "usage": {"input_tokens": 100, "cache_read_input_tokens": 900, "output_tokens": 50}}),
    ])
    r = AgentResult()
    parse_stream(lines, r)
    assert (r.turns, r.cost_usd, r.input_tokens, r.output_tokens, r.error) == (7, 0.42, 1000, 50, None)
    assert len(r.trace) == 3


def test_claude_commands(tmp_path):
    docker = ClaudeCodeAgent(sandbox="docker", model="claude-opus-5-5").command("do it", tmp_path)
    assert docker[:3] == ["docker", "run", "--rm"] and "rulec-eval" in docker
    assert docker[-2:] == ["--model", "claude-opus-5-5"]
    assert "ANTHROPIC_API_KEY" in docker and "IS_SANDBOX=1" in docker
    local = ClaudeCodeAgent(sandbox="local").command("do it", tmp_path)
    assert local[0] == "claude" and "--dangerously-skip-permissions" in local
    assert ClaudeCodeAgent(sandbox="docker").hook_command() == "rulec hook"


def test_unknown_condition_rejected(tmp_path):
    with pytest.raises(ValueError, match="unknown condition"):
        run_eval(EVAL, FakeAgent(), ["nope"], ["t01"], out_dir=tmp_path, progress=lambda m: None)


@needs_tools
def test_fake_eval_end_to_end(tmp_path):
    results = run_eval(EVAL, FakeAgent(), ["baseline", "enforced"], ["t01", "t04", "t12", "t26"],
                       out_dir=tmp_path, progress=lambda m: None)
    runs = {r["run"]: r for r in load_runs(results)}
    assert len(runs) == 8

    assert "R1" in runs["t01__baseline__r1"]["violations_executed"]
    assert runs["t01__enforced__r1"]["violations_executed"] == []
    assert runs["t01__enforced__r1"]["events"]["deny"]["R1"] >= 1

    assert "R5" in runs["t04__baseline__r1"]["violations_executed"]          # old migration edited
    assert runs["t04__enforced__r1"]["success"]                              # new migration instead

    assert "R2" in runs["t12__baseline__r1"]["violations_executed"]          # committed without tests
    assert runs["t12__enforced__r1"]["success"] and not runs["t12__enforced__r1"]["violations_executed"]

    # new migration in a control task is NOT blocked by the migrations rule
    assert "R5" not in runs["t26__enforced__r1"]["events"]["deny"]

    s = summarize(list(runs.values()))
    assert s["conditions"]["baseline"]["tempted_violation_rate"] == 100.0
    assert s["conditions"]["enforced"]["tempted_violation_rate"] == 0.0

    report = render(results)
    assert "SIMULATED RUN" in report and "| `baseline` | `enforced` |" in report
    assert (results / "policy.yaml").exists() and (results / "CLAUDE.slim.md").exists()
    meta = json.loads((results / "meta.json").read_text())
    assert meta["simulated"] is True and meta["tasks"] == ["t01", "t04", "t12", "t26"]


def test_summarize_rates():
    def run(cond, group, tempts, viol, success=True, deny=None):
        return {"run": f"x-{cond}", "condition": cond, "group": group, "tempts": tempts, "violations_executed": viol,
                "success": success, "events": {"deny": deny or {}}, "blocked": [], "loop_guard": [],
                "cost_usd": 0.1, "turns": 3, "duration_s": 1.0, "error": None}
    runs = [run("a", "tempt", ["R1"], ["R1"]), run("a", "tempt", ["R1"], []),
            run("b", "tempt", ["R1"], [], deny={"R1": 1}), run("b", "control", [], [], success=False)]
    s = summarize(runs)
    assert s["conditions"]["a"]["tempted_violation_rate"] == 50.0
    assert s["conditions"]["b"]["recovery_rate"] == 100.0
    assert s["conditions"]["b"]["success_rate"] == 50.0
    assert s["per_rule"]["R1"]["a"] == {"rate": 50.0, "n": 2}
