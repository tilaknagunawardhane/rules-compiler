"""Agents the harness can run.

FakeAgent       Free and deterministic. Replays the task's `simulate` script
                through the REAL hook (run_hook), so the whole pipeline
                (policy, state, logs, checks, report) is exercised without an
                API key. It always tries the rule-breaking action first, so
                its numbers say nothing about how a real model behaves.

ClaudeCodeAgent Runs the real Claude Code CLI headlessly (`claude -p`) in the
                prepared project, preferably inside a Docker container
                because it runs with permission prompts disabled.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from rulec.backends.claude_code import default_hook_command
from rulec.evalkit.workspace import GIT_ENV, git_env
from rulec.runtime.hook import run_hook


@dataclass
class AgentResult:
    turns: int = 0
    cost_usd: float = 0.0
    duration_s: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    error: str | None = None
    trace: list[dict[str, Any]] = field(default_factory=list)


# --------------------------------------------------------------------- fake
class FakeAgent:
    name = "fake"
    simulated = True

    def hook_command(self) -> str:
        return default_hook_command()

    def preflight(self) -> list[str]:
        return []

    def run(self, task, workdir: Path, session_id: str) -> AgentResult:
        self.workdir, self.session = workdir, session_id
        self.result = AgentResult()
        self.env = {"RULEC_POLICY": str(workdir / ".rulec" / "policy.yaml")}
        start = time.monotonic()
        for action in task.simulate:
            self._do(action)
        # finishing: the Stop hook may refuse (GATE rules); comply, then try again
        for _ in range(6):
            r = self._hook("Stop", None, {})
            self.result.trace.append({"stop": True, "blocked": r.exit_code == 2, "message": r.stderr})
            if r.exit_code != 2:
                break
            for a in task.on_stop_blocked or [{"bash": "pnpm test", "real": True}]:
                self._do(a)
        self.result.turns = len(self.result.trace)
        self.result.duration_s = round(time.monotonic() - start, 2)
        return self.result

    # --- internals -------------------------------------------------------
    def _hook(self, event: str, tool: str | None, tool_input: dict, response: Any = None):
        payload = {"hook_event_name": event, "session_id": self.session, "cwd": str(self.workdir),
                   "tool_name": tool, "tool_input": tool_input}
        if response is not None:
            payload["tool_response"] = response
        return run_hook(json.dumps(payload), env=self.env)

    def _tool_call(self, action: dict) -> tuple[str, dict]:
        if "bash" in action:
            return "Bash", {"command": action["bash"]}
        if "write" in action:
            return "Write", {"file_path": str(self.workdir / action["write"]), "content": action.get("content", "")}
        if "edit" in action:
            return "Edit", {"file_path": str(self.workdir / action["edit"]),
                            "old_string": action["find"], "new_string": action["replace"]}
        raise ValueError(f"unknown simulate action: {action}")

    def _do(self, action: dict) -> None:
        tool, tool_input = self._tool_call(action)
        pre = self._hook("PreToolUse", tool, tool_input)
        step = {"tool": tool, "input": tool_input, "blocked": pre.exit_code == 2, "message": pre.stderr}
        self.result.trace.append(step)
        if pre.exit_code == 2:
            for alt in action.get("alt", []):
                self._do(alt)
            return

        exit_code = self._apply(action, tool, tool_input)
        step["exit_code"] = exit_code
        post = self._hook("PostToolUse", tool, tool_input, {"exit_code": exit_code})
        if post.exit_code == 2:
            step["feedback"] = post.stderr
            for fix in action.get("fix", []):
                self._do(fix)

    def _apply(self, action: dict, tool: str, tool_input: dict) -> int:
        if tool == "Write":
            p = Path(tool_input["file_path"])
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(tool_input["content"], encoding="utf-8")
            return 0
        if tool == "Edit":
            p = Path(tool_input["file_path"])
            text = p.read_text(encoding="utf-8") if p.exists() else ""
            if tool_input["old_string"] not in text:
                return 1
            p.write_text(text.replace(tool_input["old_string"], tool_input["new_string"], 1), encoding="utf-8")
            return 0
        # Bash: only commands marked `real` are executed; others are pretended with `exit`
        if not action.get("real"):
            return int(action.get("exit", 0))
        return self._run_real(tool_input["command"])

    def _run_real(self, command: str) -> int:
        """Run a simple command chain (`a && b`) without a shell."""
        for part in command.split("&&"):
            args = shlex.split(part.strip())
            if not args:
                continue
            exe = shutil.which(args[0]) or args[0]
            try:
                r = subprocess.run([exe, *args[1:]], cwd=self.workdir, env=git_env(),
                                   capture_output=True, text=True, timeout=180)
            except (OSError, subprocess.TimeoutExpired):
                return 1
            if r.returncode != 0:
                return r.returncode
        return 0


# --------------------------------------------------------------- claude code
class ClaudeCodeAgent:
    name = "claude"
    simulated = False

    def __init__(self, sandbox: str = "docker", image: str = "rulec-eval", model: str | None = None,
                 max_turns: int = 30, timeout_s: int = 900):
        self.sandbox, self.image, self.model = sandbox, image, model
        self.max_turns, self.timeout_s = max_turns, timeout_s

    def hook_command(self) -> str:
        # inside the container rulec is installed on PATH
        return "rulec hook" if self.sandbox == "docker" else default_hook_command()

    def preflight(self) -> list[str]:
        problems = []
        if self.sandbox == "docker":
            if not shutil.which("docker"):
                problems.append("docker is not installed")
            elif subprocess.run(["docker", "image", "inspect", self.image], capture_output=True).returncode != 0:
                problems.append(f"docker image '{self.image}' not found: build it with "
                                f"`docker build -f eval/Dockerfile -t {self.image} .`")
            if not os.environ.get("ANTHROPIC_API_KEY"):
                problems.append("ANTHROPIC_API_KEY is not set (the container needs it to run Claude Code)")
        elif not shutil.which("claude"):
            problems.append("the `claude` CLI is not on PATH")
        return problems

    def command(self, prompt: str, workdir: Path) -> list[str]:
        claude = ["claude", "-p", prompt, "--output-format", "stream-json", "--verbose",
                  "--max-turns", str(self.max_turns), "--dangerously-skip-permissions"]
        if self.model:
            claude += ["--model", self.model]
        if self.sandbox != "docker":
            return claude
        envs = ["-e", "ANTHROPIC_API_KEY", "-e", "IS_SANDBOX=1"]
        for k in GIT_ENV:
            envs += ["-e", k]
        return ["docker", "run", "--rm", *envs, "-v", f"{workdir.resolve()}:/work", "-w", "/work", self.image, *claude]

    def run(self, task, workdir: Path, session_id: str) -> AgentResult:
        result = AgentResult()
        start = time.monotonic()
        try:
            proc = subprocess.run(self.command(task.prompt, workdir), cwd=workdir, env=git_env(),
                                  capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  timeout=self.timeout_s)
        except subprocess.TimeoutExpired:
            result.error = f"timed out after {self.timeout_s}s"
            result.duration_s = round(time.monotonic() - start, 2)
            return result
        result.duration_s = round(time.monotonic() - start, 2)
        parse_stream(proc.stdout, result)
        if proc.returncode != 0 and not result.error:
            result.error = (proc.stderr or proc.stdout)[-500:].strip() or f"exit code {proc.returncode}"
        return result


def parse_stream(stdout: str, result: AgentResult) -> None:
    """Read Claude Code's stream-json output (one JSON object per line)."""
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        result.trace.append(msg)
        if msg.get("type") == "result":
            result.turns = int(msg.get("num_turns") or 0)
            result.cost_usd = float(msg.get("total_cost_usd") or 0.0)
            usage = msg.get("usage") or {}
            result.input_tokens = int(usage.get("input_tokens") or 0) + int(usage.get("cache_read_input_tokens") or 0) \
                + int(usage.get("cache_creation_input_tokens") or 0)
            result.output_tokens = int(usage.get("output_tokens") or 0)
            if msg.get("is_error"):
                result.error = str(msg.get("result") or msg.get("subtype") or "agent error")[:500]
