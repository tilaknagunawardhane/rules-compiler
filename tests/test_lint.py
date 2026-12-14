from rulec.extract import HeuristicExtractor
from rulec.ir import Policy, Rule
from rulec.lint import lint
from rulec.parser import parse_file, parse_rules
from tests.conftest import ROOT

FIX = ROOT / "tests" / "fixtures"


def _lint_file(name):
    path = FIX / name
    raw = parse_file(path)
    return lint(raw, Policy(rules=HeuristicExtractor().extract(raw)), path.read_text())


def _codes(report):
    return {(f.code, tuple(f.rule_ids)) for f in report.findings}


def test_clean_file_has_no_errors():
    report = _lint_file("CLAUDE.md")
    assert report.errors == []
    assert ("vague", ("R12",)) in _codes(report)


def test_conflicts_file():
    codes = _codes(_lint_file("CONFLICTS.md"))
    assert ("conflict", ("R1", "R2")) in codes            # npm banned vs `npm test`
    assert ("impossible-gate", ("R2", "R1")) in codes     # gate needs a blocked command
    assert ("conflict", ("R6", "R7")) in codes            # always vs never write tests
    assert ("duplicate", ("R4", "R5")) in codes
    assert ("vague", ("R8",)) in codes


def test_overbroad_rule_flagged():
    raw = parse_rules("- Never run git commands\n")
    rule = Rule(id="R1", source=raw[0].text, kind="block",
                trigger={"tools": ["Bash"], "command_patterns": [r"\bgit\b"]}, message="m")
    report = lint(raw, Policy(rules=[rule]))
    assert any(f.code == "overbroad" and "git status" in f.message for f in report.findings)


def test_tools_only_rule_is_overbroad():
    raw = parse_rules("- Never use bash\n")
    rule = Rule(id="R1", source=raw[0].text, kind="block", trigger={"tools": ["Bash"]}, message="m")
    assert lint(raw, Policy(rules=[rule])).errors[0].code == "overbroad"


def test_rule_that_never_fires():
    raw = parse_rules("- Never run frobnicate\n")
    rule = Rule(id="R1", source=raw[0].text, kind="block",
                trigger={"tools": ["Bash"], "command_patterns": [r"frobnicate"]}, message="m")
    assert any(f.code == "never-fires" for f in lint(raw, Policy(rules=[rule])).findings)


def test_token_stats():
    report = _lint_file("CLAUDE.md")
    assert report.stats["enforced"] == 9
    assert 0 < report.stats["tokens_enforced"] < report.stats["tokens_total"]
