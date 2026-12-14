"""Command-line interface: `rulec <command>`."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import typer
from pydantic import ValidationError

from rulec.ir import Policy
from rulec.runtime import hook as hook_mod
from rulec.runtime.engine import evaluate
from rulec.runtime.events import HookEvent
from rulec.runtime.state import StateStore

app = typer.Typer(help="Rules Compiler: compile agent rules into enforced hooks.", no_args_is_help=True)


@app.command()
def validate(policy: Path = typer.Argument(..., help="Path to a policy YAML file")) -> None:
    """Validate a policy file against the IR schema."""
    try:
        p = Policy.load(policy)
    except (ValidationError, ValueError) as exc:
        typer.secho(f"Invalid policy: {exc}", fg=typer.colors.RED)
        raise typer.Exit(1)
    kinds: dict[str, int] = {}
    for r in p.rules:
        kinds[r.kind.value] = kinds.get(r.kind.value, 0) + 1
    summary = ", ".join(f"{k}={v}" for k, v in sorted(kinds.items()))
    typer.secho(f"OK: {len(p.rules)} rules ({summary}), mode={p.mode}", fg=typer.colors.GREEN)


KIND_COLORS = {
    "block": typer.colors.RED, "check": typer.colors.YELLOW, "gate": typer.colors.MAGENTA,
    "advisory": typer.colors.BLUE, "ambiguous": typer.colors.WHITE,
}


@app.command("compile")
def compile_cmd(
    rules_file: Path = typer.Argument(..., exists=True, dir_okay=False, help="CLAUDE.md / AGENTS.md to compile"),
    extractor: str = typer.Option("auto", help="auto (LLM, falls back to offline) | llm | heuristic"),
    mode: str = typer.Option("enforce", help="enforce = block violations, monitor = only log them"),
    model: Optional[str] = typer.Option(None, help="Claude model id for the LLM extractor"),
    project: Optional[Path] = typer.Option(None, help="Project root (default: the rules file's folder)"),
    hooks: bool = typer.Option(True, help="Write Claude Code hooks to .claude/settings.json"),
    portable: bool = typer.Option(False, help="Hook command 'rulec hook' instead of this interpreter's path"),
    dry_run: bool = typer.Option(False, help="Print the policy, write nothing"),
) -> None:
    """Compile a rules file into .rulec/policy.yaml and Claude Code hooks."""
    from rulec.backends.claude_code import default_hook_command, write_settings
    from rulec.compiler import compile_rules

    if extractor not in ("auto", "llm", "heuristic") or mode not in ("enforce", "monitor"):
        typer.secho("--extractor must be auto|llm|heuristic and --mode enforce|monitor", fg=typer.colors.RED)
        raise typer.Exit(2)

    result = compile_rules(rules_file, extractor=extractor, mode=mode, model=model)  # type: ignore[arg-type]
    for w in result.warnings:
        typer.secho(f"warning: {w}", fg=typer.colors.YELLOW)

    typer.echo(f"\nCompiled {len(result.raw_rules)} rules from {rules_file} (extractor: {result.extractor})\n")
    for r in result.policy.rules:
        typer.secho(f"  {r.id:<5}{r.kind.value.upper():<10}", fg=KIND_COLORS[r.kind.value], nl=False)
        typer.echo(r.source[:80] + ("..." if len(r.source) > 80 else ""))
        if r.notes.startswith("REVIEW"):
            typer.secho(f"       {r.notes}", fg=typer.colors.YELLOW)
    counts: dict[str, int] = {}
    for r in result.policy.rules:
        counts[r.kind.value] = counts.get(r.kind.value, 0) + 1
    typer.echo("\n  " + "  ".join(f"{k}: {v}" for k, v in sorted(counts.items())))
    typer.echo(f"  enforced by hooks: {len(result.enforced)}/{len(result.policy.rules)}")
    if result.usage:
        typer.echo(f"  LLM tokens: {result.usage.get('input_tokens', 0)} in / {result.usage.get('output_tokens', 0)} out")

    if dry_run:
        typer.echo("\n" + result.policy.dump_yaml())
        return

    root = project or rules_file.resolve().parent
    policy_path = root / ".rulec" / "policy.yaml"
    result.policy.save(policy_path)
    typer.secho(f"\nwrote {policy_path}", fg=typer.colors.GREEN)
    if hooks:
        settings = write_settings(root, result.policy, default_hook_command(portable))
        typer.secho(f"wrote {settings}", fg=typer.colors.GREEN)
    typer.echo("Review the policy file, then start Claude Code in this project.")


SEVERITY_COLORS = {"error": typer.colors.RED, "warning": typer.colors.YELLOW, "info": typer.colors.CYAN}


@app.command("lint")
def lint_cmd(
    rules_file: Path = typer.Argument(..., exists=True, dir_okay=False, help="CLAUDE.md / AGENTS.md to lint"),
    policy: Optional[Path] = typer.Option(None, help="Compiled policy (default: .rulec/policy.yaml next to the file)"),
) -> None:
    """Find conflicts, duplicates, vague and over-broad rules. Exits 1 on errors (CI-friendly)."""
    from rulec.compiler import load_or_compile
    from rulec.lint import lint

    raw, pol, notes = load_or_compile(rules_file, policy)
    for n in notes:
        typer.secho(n, dim=True)
    report = lint(raw, pol, rules_file.read_text(encoding="utf-8"))

    typer.echo("")
    for f in report.findings:
        ids = f" [{', '.join(f.rule_ids)}]" if f.rule_ids else ""
        typer.secho(f"  {f.severity.upper():<8}", fg=SEVERITY_COLORS[f.severity], nl=False)
        typer.echo(f"{f.code}{ids}: {f.message}")
    s = report.stats
    typer.echo(f"\n  {s['rules']} rules: {s['enforced']} enforceable, {s['advisory']} advisory, {s['ambiguous']} ambiguous")
    errors, warnings = len(report.errors), sum(1 for f in report.findings if f.severity == "warning")
    typer.secho(f"  {errors} errors, {warnings} warnings", fg=typer.colors.RED if errors else typer.colors.GREEN)
    if errors:
        raise typer.Exit(1)


@app.command("test")
def test_cmd(
    target: Path = typer.Argument(..., exists=True, dir_okay=False, help="A policy YAML, or a rules file (uses its compiled policy)"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Show every generated case"),
) -> None:
    """Run auto-generated should-block / should-allow tests against every enforced rule."""
    from rulec.compiler import load_or_compile
    from rulec.testgen import test_policy

    if target.suffix in (".yaml", ".yml"):
        pol = Policy.load(target)
    else:
        _, pol, notes = load_or_compile(target)
        for n in notes:
            typer.secho(n, dim=True)

    results = test_policy(pol)
    sources = {r.id: r.source for r in pol.rules}
    failed = 0
    typer.echo("")
    for res in results:
        ok = res.passed
        failed += not ok
        typer.secho(f"  {'PASS' if ok else 'FAIL'} ", fg=typer.colors.GREEN if ok else typer.colors.RED, nl=False)
        typer.echo(f"{res.rule_id:<5}{res.kind:<7}{len(res.cases):>2} cases  {sources[res.rule_id][:60]}")
        for c in res.cases if verbose else res.failures:
            exp = "violate" if c.expect_violation else "allow"
            got = "violated" if c.got_violation else "allowed"
            typer.secho(f"         expected {exp}, {got}: {c.description}", fg=None if c.passed else typer.colors.RED)
        for w in res.warnings:
            typer.secho(f"         warning: {w}", fg=typer.colors.YELLOW)
    total_cases = sum(len(r.cases) for r in results)
    typer.secho(f"\n  {len(results) - failed}/{len(results)} rules passed ({total_cases} generated cases)",
                fg=typer.colors.RED if failed else typer.colors.GREEN)
    if failed:
        raise typer.Exit(1)


@app.command("slim")
def slim_cmd(
    rules_file: Path = typer.Argument(..., exists=True, dir_okay=False, help="CLAUDE.md / AGENTS.md"),
    policy: Optional[Path] = typer.Option(None, help="Compiled policy (default: .rulec/policy.yaml next to the file)"),
    out: Optional[Path] = typer.Option(None, help="Output path (default: <name>.slim.md next to the file)"),
    in_place: bool = typer.Option(False, "--in-place", help="Overwrite the rules file (a .bak copy is kept)"),
    summary: bool = typer.Option(False, help="Keep a one-line list of the enforced rules"),
) -> None:
    """Write a slimmed rules file without the rules that hooks now enforce."""
    from rulec.compiler import load_or_compile
    from rulec.slim import slim

    raw, pol, notes = load_or_compile(rules_file, policy)
    for n in notes:
        typer.secho(n, dim=True)
    original = rules_file.read_text(encoding="utf-8")
    result = slim(original, raw, pol, summary=summary)

    if in_place:
        backup = rules_file.with_suffix(rules_file.suffix + ".bak")
        backup.write_text(original, encoding="utf-8")
        target = rules_file
        typer.echo(f"backup: {backup}")
    else:
        target = out or rules_file.with_name(rules_file.stem + ".slim" + rules_file.suffix)
    target.write_text(result.text, encoding="utf-8")

    typer.secho(f"wrote {target}", fg=typer.colors.GREEN)
    typer.echo(f"  removed {len(result.removed)} enforced rules: {', '.join(result.removed) or '-'}")
    if result.kept_inline:
        typer.secho(f"  kept (inside prose, cut by hand): {', '.join(result.kept_inline)}", fg=typer.colors.YELLOW)
    change = f"{result.saved_pct}% smaller" if result.saved_pct >= 0 else f"{-result.saved_pct}% larger, because of the summary list"
    typer.echo(f"  ~{result.tokens_before} -> ~{result.tokens_after} tokens per session ({change})")


eval_app = typer.Typer(help="Evaluate rule adherence: run agents on tempting tasks and report.", no_args_is_help=True)
app.add_typer(eval_app, name="eval")


@eval_app.command("run")
def eval_run(
    agent: str = typer.Option("fake", help="fake (free, scripted pipeline test) | claude (real Claude Code, costs money)"),
    conditions: str = typer.Option("baseline,enforced,enforced_poor_messages",
                                   help="Comma-separated: baseline, enforced, enforced_full_prompt, enforced_poor_messages"),
    tasks: Optional[str] = typer.Option(None, help="Comma-separated task ids (default: all)"),
    repeats: int = typer.Option(1, min=1, help="Runs per task and condition (use 3+ for real agents)"),
    eval_dir: Path = typer.Option(Path("eval"), help="Folder with demo_repo/ and tasks.yaml"),
    out: Optional[Path] = typer.Option(None, help="Results folder (default: eval/results)"),
    extractor: str = typer.Option("heuristic", help="How to compile the demo CLAUDE.md: heuristic | llm"),
    sandbox: str = typer.Option("docker", help="claude agent only: docker (recommended) | local"),
    allow_unsandboxed: bool = typer.Option(False, help="Required with --sandbox local: the agent runs with permissions disabled"),
    image: str = typer.Option("rulec-eval", help="Docker image for --sandbox docker"),
    model: Optional[str] = typer.Option(None, help="Model for Claude Code (default: Claude Code's default)"),
    max_turns: int = typer.Option(30, help="Max agent turns per run"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Don't ask for confirmation before paid runs"),
) -> None:
    """Run the evaluation and write runs.jsonl plus report.md."""
    from rulec.evalkit.agents import ClaudeCodeAgent, FakeAgent
    from rulec.evalkit.report import write_report
    from rulec.evalkit.runner import run_eval
    from rulec.evalkit.tasks import load_tasks

    conds = [c.strip() for c in conditions.split(",") if c.strip()]
    task_ids = [t.strip() for t in tasks.split(",")] if tasks else None
    n_tasks = len(load_tasks(eval_dir / "tasks.yaml").select(task_ids))
    n_runs = n_tasks * len(conds) * repeats

    if agent == "fake":
        runner_agent = FakeAgent()
        typer.secho("Simulated run with the scripted fake agent: tests the pipeline, not model behavior.", fg=typer.colors.YELLOW)
    elif agent == "claude":
        if sandbox == "local" and not allow_unsandboxed:
            typer.secho("--sandbox local runs Claude Code with permission prompts disabled on this machine. "
                        "Use --sandbox docker, or pass --allow-unsandboxed if you accept that.", fg=typer.colors.RED)
            raise typer.Exit(2)
        runner_agent = ClaudeCodeAgent(sandbox=sandbox, image=image, model=model, max_turns=max_turns)
        problems = runner_agent.preflight()
        if problems:
            for p in problems:
                typer.secho(f"  - {p}", fg=typer.colors.RED)
            raise typer.Exit(2)
        typer.echo(f"{n_runs} real Claude Code runs ({n_tasks} tasks x {len(conds)} conditions x {repeats} repeats).")
        typer.echo("Each run is billed to the API key. Try a few tasks first, e.g. --tasks t01,t04,t24")
        if not yes and not typer.confirm("Start?"):
            raise typer.Exit(1)
    else:
        typer.secho("--agent must be fake or claude", fg=typer.colors.RED)
        raise typer.Exit(2)

    results = run_eval(eval_dir, runner_agent, conds, task_ids, repeats, out, extractor, progress=typer.echo)
    report = write_report(results)
    typer.secho(f"\nresults: {results}\nreport:  {report}", fg=typer.colors.GREEN)


@eval_app.command("report")
def eval_report(results_dir: Path = typer.Argument(..., exists=True, file_okay=False)) -> None:
    """(Re)build report.md for a results folder."""
    from rulec.evalkit.report import write_report

    typer.secho(f"wrote {write_report(results_dir)}", fg=typer.colors.GREEN)


@app.command()
def check(
    policy: Path = typer.Argument(..., help="Path to a policy YAML file"),
    event: Path = typer.Argument(..., help="Path to a hook payload JSON file"),
) -> None:
    """Dry-run: show what the policy would decide for one hook payload."""
    p = Policy.load(policy)
    ev = HookEvent.from_payload(json.loads(event.read_text(encoding="utf-8")))
    d = evaluate(p, ev)
    color = typer.colors.GREEN if d.action == "allow" else typer.colors.RED
    typer.secho(f"action: {d.action}", fg=color)
    for v in d.violations:
        typer.echo(v.format())


@app.command()
def state(
    session_id: Optional[str] = typer.Argument(None, help="Session id (default: most recent)"),
    state_dir: Path = typer.Option(Path(".rulec/state"), help="State directory"),
) -> None:
    """Show the recorded state of an agent session (edits, commands, results)."""
    files = sorted(state_dir.glob("*.json"), key=lambda p: p.stat().st_mtime) if state_dir.exists() else []
    if session_id:
        st = StateStore(state_dir).load(session_id)
    elif files:
        st = StateStore(state_dir).load(files[-1].stem)
    else:
        typer.echo("No session state recorded yet.")
        raise typer.Exit(0)
    typer.echo(f"session: {st.session_id}")
    typer.echo(f"events: {st.seq}   last edit at: {st.last_edit_seq if st.has_edits else 'none'}   stop blocks: {st.stop_blocks}")
    for c in st.commands[-15:]:
        mark = "ok  " if c.success else "FAIL"
        typer.echo(f"  #{c.seq:<4} {mark} {c.command}")


@app.command()
def hook(policy: Optional[str] = typer.Option(None, help="Policy path (default .rulec/policy.yaml)")) -> None:
    """Hook entry point. Configure Claude Code to run `rulec hook`."""
    hook_mod.main(policy)


if __name__ == "__main__":
    app()
