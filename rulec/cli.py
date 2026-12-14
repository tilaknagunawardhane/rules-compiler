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
def hook(policy: Optional[str] = typer.Option(None, help="Policy path (default .rulec/policy.yaml)")) -> None:
    """Hook entry point. Configure Claude Code to run `rulec hook`."""
    hook_mod.main(policy)


if __name__ == "__main__":
    app()
