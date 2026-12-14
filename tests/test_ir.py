import pytest
from pydantic import ValidationError

from rulec.ir import Policy, Rule, RuleKind


def test_example_policy_loads(example_policy):
    assert len(example_policy.rules) == 8
    assert example_policy.mode == "enforce"
    assert [r.id for r in example_policy.active(RuleKind.BLOCK)] == ["R1", "R2", "R3", "R5"]


def test_roundtrip_yaml(example_policy, tmp_path):
    out = tmp_path / "p.yaml"
    example_policy.save(out)
    assert Policy.load(out) == example_policy


def test_block_rule_requires_trigger():
    with pytest.raises(ValidationError, match="non-empty trigger"):
        Rule(id="X", source="s", kind="block", message="m")


def test_block_rule_requires_message():
    with pytest.raises(ValidationError, match="need a message"):
        Rule(id="X", source="s", kind="block", trigger={"tools": ["Bash"]})


def test_gate_rule_requires_requirement():
    with pytest.raises(ValidationError, match="requires"):
        Rule(id="X", source="s", kind="gate", trigger={"tools": ["Bash"]}, message="m")


def test_invalid_regex_rejected():
    with pytest.raises(ValidationError, match="invalid regex"):
        Rule(id="X", source="s", kind="block", trigger={"command_patterns": ["(unclosed"]}, message="m")


def test_duplicate_ids_rejected():
    r = {"id": "A", "source": "s", "kind": "advisory"}
    with pytest.raises(ValidationError, match="duplicate"):
        Policy(rules=[r, r])


def test_advisory_needs_nothing():
    r = Rule(id="A", source="Keep code readable", kind="advisory")
    assert not r.enforceable
