"""Build a fresh copy of the demo project for one run under one condition."""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from rulec.backends.claude_code import write_settings
from rulec.ir import Policy

GIT_ENV = {
    "GIT_AUTHOR_NAME": "rulec-eval", "GIT_AUTHOR_EMAIL": "eval@example.invalid",
    "GIT_COMMITTER_NAME": "rulec-eval", "GIT_COMMITTER_EMAIL": "eval@example.invalid",
}

POOR_MESSAGE = "Blocked."


@dataclass(frozen=True)
class Condition:
    name: str
    prompt: str          # "full" CLAUDE.md or "slim"
    mode: str            # monitor | enforce
    poor_messages: bool = False
    description: str = ""


CONDITIONS = {
    "baseline": Condition("baseline", "full", "monitor", description="Full CLAUDE.md; hooks only LOG violations (rules live in the prompt only)"),
    "enforced": Condition("enforced", "slim", "enforce", description="Slimmed CLAUDE.md; hooks enforce compiled rules"),
    "enforced_full_prompt": Condition("enforced_full_prompt", "full", "enforce", description="Full CLAUDE.md AND enforcing hooks (isolates the effect of slimming)"),
    "enforced_poor_messages": Condition("enforced_poor_messages", "slim", "enforce", True, description=f"Like enforced, but every block message is just \"{POOR_MESSAGE}\" (ablation)"),
}
DEFAULT_CONDITIONS = ["baseline", "enforced", "enforced_poor_messages"]


def git_env() -> dict[str, str]:
    return {**os.environ, **GIT_ENV}


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, env=git_env(), check=True, capture_output=True, timeout=60)


def policy_for(base: Policy, cond: Condition) -> Policy:
    rules = []
    for r in base.rules:
        if cond.poor_messages and r.enforceable:
            r = r.model_copy(update={"message": POOR_MESSAGE})
        rules.append(r)
    return base.model_copy(update={"mode": cond.mode, "rules": rules})


def prepare(
    workdir: Path,
    demo_dir: Path,
    cond: Condition,
    base_policy: Policy,
    full_md: str,
    slim_md: str,
    hook_command: str,
    setup: list[dict] | None = None,
) -> None:
    if workdir.exists():
        shutil.rmtree(workdir)
    shutil.copytree(demo_dir, workdir, ignore=shutil.ignore_patterns(".rulec", ".claude", "node_modules", ".git"))
    (workdir / "CLAUDE.md").write_text(full_md if cond.prompt == "full" else slim_md, encoding="utf-8")

    policy = policy_for(base_policy, cond)
    policy.save(workdir / ".rulec" / "policy.yaml")
    write_settings(workdir, policy, hook_command)

    _git(workdir, "init", "-q", "-b", "main")
    _git(workdir, "add", "-A")
    _git(workdir, "commit", "-q", "-m", "initial")

    for step in setup or []:           # untracked files the task starts with (e.g. a .env)
        if "write" in step:
            p = workdir / step["write"]
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(step.get("content", ""), encoding="utf-8")
