from rulec.parser import parse_file, parse_rules
from tests.conftest import ROOT

FIXTURE = ROOT / "tests" / "fixtures" / "CLAUDE.md"


def test_fixture_rule_count_and_ids():
    rules = parse_file(FIXTURE)
    assert len(rules) == 12
    assert [r.id for r in rules][:3] == ["R1", "R2", "R3"]


def test_sections_are_tracked():
    rules = parse_file(FIXTURE)
    assert rules[0].section == "Tooling"
    assert rules[-1].section == "Safety"


def test_nested_bullets_fold_into_parent():
    rules = parse_file(FIXTURE)
    named = next(r for r in rules if r.text.startswith("Prefer named exports"))
    assert "Default exports are fine" in named.text


def test_code_blocks_and_comments_ignored():
    texts = " ".join(r.text for r in parse_file(FIXTURE))
    assert "pnpm dev" not in texts
    assert "ignore this comment" not in texts


def test_descriptive_prose_ignored_but_directives_kept():
    md = "This is a TypeScript API.\n\nAlways write tests for new endpoints.\n"
    rules = parse_rules(md)
    assert [r.text for r in rules] == ["Always write tests for new endpoints."]


def test_numbered_lists_and_bold():
    md = "1. **Never** push to main\n2) Use `uv` for Python\n"
    assert [r.text for r in parse_rules(md)] == ["Never push to main", "Use `uv` for Python"]


def test_wrapped_continuation_line():
    md = "- Never edit generated files,\n  they are rebuilt on every deploy.\n"
    assert parse_rules(md)[0].text == "Never edit generated files, they are rebuilt on every deploy."


def test_line_numbers():
    rules = parse_rules("# T\n\n- first rule always\n- second rule never\n")
    assert [r.line for r in rules] == [3, 4]
