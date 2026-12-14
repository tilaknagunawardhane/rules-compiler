import shutil

from typer.testing import CliRunner

from rulec.cli import app
from rulec.extract import HeuristicExtractor
from rulec.ir import Policy
from rulec.parser import parse_file, parse_rules
from rulec.slim import slim
from tests.conftest import ROOT

FIXTURE = ROOT / "tests" / "fixtures" / "CLAUDE.md"
runner = CliRunner()


def _slim(md, **kw):
    raw = parse_rules(md)
    return slim(md, raw, Policy(rules=HeuristicExtractor().extract(raw)), **kw)


def test_fixture_slim():
    md = FIXTURE.read_text()
    raw = parse_file(FIXTURE)
    res = slim(md, raw, Policy(rules=HeuristicExtractor().extract(raw)))
    assert res.removed == ["R1", "R2", "R3", "R4", "R6", "R8", "R9", "R10", "R11"]
    assert "Use pnpm" not in res.text and "db/migrations" not in res.text
    assert "Keep functions small" in res.text and "Be careful" in res.text
    assert "Default exports are fine" in res.text           # nested bullet of a kept rule
    assert "## Tooling" not in res.text                      # section became empty
    assert "pnpm dev" in res.text                            # code blocks untouched
    assert res.tokens_after < res.tokens_before and res.saved_pct > 30


def test_nested_bullets_of_removed_rule_go_too():
    res = _slim("# T\n\n- Never edit `db/migrations/`\n  - they are applied in production\n- Keep it simple\n")
    assert "applied in production" not in res.text
    assert "Keep it simple" in res.text


def test_parent_section_kept_when_child_has_content():
    md = "# T\n\n## Rules\n\n### Tools\n- Use pnpm, never npm.\n\n### Style\n- Keep it simple\n"
    res = _slim(md)
    assert "## Rules" in res.text and "### Style" in res.text and "### Tools" not in res.text


def test_prose_rule_cut_from_paragraph():
    res = _slim("# T\n\nNever force push to main.\n\n- Keep it simple\n")
    assert "force push" not in res.text


def test_summary_option():
    res = _slim("# T\n\n- Use pnpm, never npm.\n", summary=True)
    assert "## Enforced automatically" in res.text and "- Use pnpm, never npm." in res.text


def test_cli_slim_default_and_in_place(tmp_path):
    shutil.copy(FIXTURE, tmp_path / "CLAUDE.md")
    r = runner.invoke(app, ["slim", str(tmp_path / "CLAUDE.md")])
    assert r.exit_code == 0, r.output
    assert (tmp_path / "CLAUDE.slim.md").exists()
    assert (tmp_path / "CLAUDE.md").read_text() == FIXTURE.read_text()     # original untouched

    r = runner.invoke(app, ["slim", str(tmp_path / "CLAUDE.md"), "--in-place"])
    assert r.exit_code == 0
    assert (tmp_path / "CLAUDE.md.bak").read_text() == FIXTURE.read_text()
    assert "Use pnpm" not in (tmp_path / "CLAUDE.md").read_text()


def test_cli_lint_and_test_exit_codes(tmp_path):
    assert runner.invoke(app, ["lint", str(FIXTURE)]).exit_code == 0
    assert runner.invoke(app, ["lint", str(FIXTURE.with_name("CONFLICTS.md"))]).exit_code == 1
    r = runner.invoke(app, ["test", str(ROOT / "examples" / "policy.example.yaml")])
    assert r.exit_code == 0 and "7/7 rules passed" in r.output


def test_stale_policy_detected(tmp_path):
    shutil.copy(FIXTURE, tmp_path / "CLAUDE.md")
    runner.invoke(app, ["compile", str(tmp_path / "CLAUDE.md"), "--extractor", "heuristic", "--no-hooks"])
    (tmp_path / "CLAUDE.md").write_text("# T\n\n- Use uv instead of pip\n")
    r = runner.invoke(app, ["lint", str(tmp_path / "CLAUDE.md")])
    assert "out of date" in r.output
