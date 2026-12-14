import pytest

from rulec.extract import HeuristicExtractor
from rulec.ir import RuleKind
from rulec.parser import RawRule, parse_file
from rulec.runtime.engine import evaluate
from rulec.ir import Policy
from tests.conftest import ROOT, make_event

H = HeuristicExtractor()


def one(text):
    return H.extract_one(RawRule(id="R1", text=text))


def test_fixture_classification():
    rules = H.extract(parse_file(ROOT / "tests" / "fixtures" / "CLAUDE.md"))
    kinds = [r.kind.value for r in rules]
    assert kinds == [
        "block", "gate", "gate", "block",          # Tooling
        "advisory", "check", "advisory",           # Code style
        "block", "block", "block", "block", "ambiguous",  # Safety
    ]
    assert all(r.origin == "heuristic" for r in rules)


@pytest.mark.parametrize(
    "text,kind",
    [
        ("Use pnpm, never npm.", RuleKind.BLOCK),
        ("Use uv instead of pip", RuleKind.BLOCK),
        ("Never run `rm -rf` in the repo", RuleKind.BLOCK),
        ("Don't push --force", RuleKind.BLOCK),
        ("Always run tests before you commit", RuleKind.GATE),
        ("Never finish with failing tests", RuleKind.GATE),
        ("No debugger statements in src/", RuleKind.CHECK),
        ("Never modify `package-lock.json`", RuleKind.BLOCK),
        ("Write clear commit messages", RuleKind.ADVISORY),
        ("Use your judgment and be careful when needed", RuleKind.AMBIGUOUS),
    ],
)
def test_kinds(text, kind):
    assert one(text).kind == kind


def test_preferred_tool_regex_does_not_hit_preferred():
    r = one("Use pnpm, never npm.")
    pol = Policy(rules=[r])
    assert evaluate(pol, make_event(tool="Bash", command="npm i")).action == "deny"
    assert evaluate(pol, make_event(tool="Bash", command="pnpm i")).action == "allow"


def test_test_command_from_backticks():
    r = one("Run `pytest -q` before committing")
    assert r.requires and "pytest" in r.requires.command_pattern


def test_protected_path_globs():
    r = one("Never edit files in `db/migrations/`")
    assert r.trigger.path_globs == ["db/migrations/**"]
    assert "Bash" in r.trigger.tools


def test_code_rule_scope_excludes_alternative_path():
    r = one("Don't use `console.log` in production code; use the logger in `src/lib/logger.ts`.")
    assert r.trigger.path_globs == ["src/**"]
    assert "logger" in r.message


def test_compiled_rules_are_valid_ir():
    for r in H.extract(parse_file(ROOT / "tests" / "fixtures" / "CLAUDE.md")):
        Policy(rules=[r])  # re-validates


def test_protected_path_messages_match_the_rule():
    new_one = one("Never edit files in `db/migrations/`; add a new migration instead.")
    assert new_one.trigger.existing_files_only and "Create a new file" in new_one.message
    generated = one("`src/generated/` is auto-generated, do not edit it.")
    assert "generated from" in generated.message
    plain = one("Never modify `config/prod.yaml`.")
    assert "Ask the user" in plain.message and "generated" not in plain.message
