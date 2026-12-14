from rulec.runtime.engine import evaluate
from tests.conftest import CWD, make_event


def test_blocks_migration_edit(example_policy):
    d = evaluate(example_policy, make_event(tool="Edit", file_path=f"{CWD}/db/migrations/001.sql"))
    assert d.action == "deny"
    assert [v.rule_id for v in d.violations] == ["R1"]
    assert "Create a new migration" in d.message()


def test_blocks_npm(example_policy):
    d = evaluate(example_policy, make_event(tool="Bash", command="npm install"))
    assert d.action == "deny" and d.violations[0].rule_id == "R2"


def test_blocks_force_push(example_policy):
    assert evaluate(example_policy, make_event(tool="Bash", command="git push --force origin main")).action == "deny"
    assert evaluate(example_policy, make_event(tool="Bash", command="git push -f")).action == "deny"
    assert evaluate(example_policy, make_event(tool="Bash", command="git push origin main")).action == "allow"


def test_allows_normal_work(example_policy):
    assert evaluate(example_policy, make_event(tool="Edit", file_path=f"{CWD}/src/app.ts", new_string="x")).action == "allow"
    assert evaluate(example_policy, make_event(tool="Bash", command="pnpm test")).action == "allow"


def test_check_rule_runs_post_tool(example_policy):
    ev_pre = make_event("PreToolUse", tool="Write", file_path="src/a.ts", content="console.log(1)")
    ev_post = make_event("PostToolUse", tool="Write", file_path="src/a.ts", content="console.log(1)")
    assert evaluate(example_policy, ev_pre).action == "allow"   # CHECK doesn't block pre-tool
    d = evaluate(example_policy, ev_post)
    assert d.action == "feedback" and d.violations[0].rule_id == "R4"


def test_monitor_mode_only_logs(example_policy):
    example_policy.mode = "monitor"
    d = evaluate(example_policy, make_event(tool="Bash", command="npm install"))
    assert d.violated and d.action == "log"


def test_disabled_rule_ignored(example_policy):
    for r in example_policy.rules:
        if r.id == "R2":
            r.enabled = False
    assert evaluate(example_policy, make_event(tool="Bash", command="npm install")).action == "allow"
