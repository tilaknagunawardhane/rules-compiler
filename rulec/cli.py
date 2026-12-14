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
