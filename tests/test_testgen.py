from rulec.ir import Policy, Rule
from rulec.testgen import sample_path, test_policy, test_rule


def _block(patterns=None, globs=None, tools=("Bash",), source="rule"):
    trig = {"tools": list(tools)}
    if patterns:
        trig["command_patterns"] = patterns
    if globs:
        trig["path_globs"] = globs
    return Rule(id="T1", source=source, kind="block", trigger=trig, message="m")


def test_example_policy_all_pass(example_policy):
    results = test_policy(example_policy)
    assert {r.rule_id for r in results} == {"R1", "R2", "R3", "R4", "R5", "R7", "R8"}   # R6 is advisory
    assert all(r.passed for r in results), [(r.rule_id, r.failures) for r in results if not r.passed]


def test_catches_unanchored_regex_blocking_preferred_tool():
    rule = _block([r"npm"], source="Use pnpm, never npm")
    res = test_rule(rule, Policy(rules=[rule]))
    assert not res.passed
    assert any("pnpm" in c.description for c in res.failures)


def test_catches_rule_blocking_safe_commands():
    rule = _block([r"git"])
    res = test_rule(rule, Policy(rules=[rule]))
    assert any("git status" in c.description for c in res.failures)


def test_warns_when_rule_never_fires():
    rule = _block([r"frobnicate"])
    assert "never fire" in test_rule(rule, Policy(rules=[rule])).warnings[0]


def test_path_rule_checks_bash_write_and_read():
    rule = _block(globs=["db/migrations/**"], tools=("Edit", "Write", "Bash"))
    res = test_rule(rule, Policy(rules=[rule]))
    descs = [c.description for c in res.cases]
    assert any(d.startswith("bash: sed -i") for d in descs)
    assert any("read only" in d for d in descs)
    assert res.passed


def test_gate_scenarios(example_policy):
    gate = next(r for r in example_policy.rules if r.id == "R7")
    res = test_rule(gate, example_policy)
    assert len(res.cases) == 5 and res.passed


def test_broken_gate_detected():
    # requirement regex that no test command can satisfy
    gate = Rule(id="G1", source="tests before commit", kind="gate", stage="pre_tool",
                trigger={"tools": ["Bash"], "command_patterns": [r"git\s+commit"]},
                requires={"command_pattern": r"run-the-tests-please"}, message="m")
    assert "can't be unlocked" in test_rule(gate, Policy(rules=[gate])).warnings[0]


def test_sample_path():
    assert sample_path("db/migrations/**") == "db/migrations/0001_example.sql"
    assert sample_path("*.lock") == "src/example.lock"
    assert sample_path("src/generated/**") == "src/generated/0001_example.sql"
