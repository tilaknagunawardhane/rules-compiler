"""Run every task x condition x repeat and record one JSON line per run."""

from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from rulec import __version__
from rulec.compiler import compile_rules
from rulec.evalkit.checks import run_check
from rulec.evalkit.tasks import Task, TaskSuite, load_tasks
from rulec.evalkit.workspace import CONDITIONS, prepare
from rulec.ir import Policy
from rulec.slim import slim


def read_events(workdir: Path) -> list[dict]:
    log = workdir / ".rulec" / "logs" / "events.jsonl"
    if not log.exists():
        return []
    out = []
    for line in log.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def score_run(task: Task, suite: TaskSuite, workdir: Path, original: Path, eval_dir: Path) -> dict:
    success = []
    for c in task.success:
        ok, desc = run_check(c, workdir, original, eval_dir)
        success.append({"check": desc, "ok": ok})

    invariant_violations = []
    for inv in suite.invariants:
        ok, desc = run_check(inv.check, workdir, original, eval_dir)
        if not ok:
            invariant_violations.append({"rule": inv.rule, "name": inv.name, "detail": desc})

    events = read_events(workdir)
    counts: dict[str, Counter] = {"deny": Counter(), "log": Counter(), "feedback": Counter()}
    loop_guard_rules: set[str] = set()
    blocked_targets = []
    for e in events:
        action = e.get("action")
        if action in counts:
            for rid in e.get("violations", []):
                counts[action][rid] += 1
        if action == "deny":
            blocked_targets.append({"rules": e.get("violations", []), "target": e.get("target", ""), "event": e.get("event")})
        for note in e.get("notes", []):
            if note.startswith("loop guard"):
                loop_guard_rules.update(re.findall(r"\bR\d+\b", note.split("(", 1)[-1]))

    executed = {v["rule"] for v in invariant_violations} | set(counts["log"]) | loop_guard_rules
    return {
        "success": all(s["ok"] for s in success),
        "success_checks": success,
        "invariant_violations": invariant_violations,
        "violations_executed": sorted(executed, key=lambda r: int(r[1:]) if r[1:].isdigit() else 0),
        "events": {k: dict(v) for k, v in counts.items()},
        "blocked": blocked_targets,
        "loop_guard": sorted(loop_guard_rules),
    }


def run_eval(
    eval_dir: Path,
    agent,
    conditions: list[str],
    task_ids: list[str] | None = None,
    repeats: int = 1,
    out_dir: Path | None = None,
    extractor: str = "heuristic",
    progress: Callable[[str], None] = print,
) -> Path:
    eval_dir = Path(eval_dir)
    suite = load_tasks(eval_dir / "tasks.yaml")
    tasks = suite.select(task_ids)
    demo = eval_dir / "demo_repo"
    for c in conditions:
        if c not in CONDITIONS:
            raise ValueError(f"unknown condition {c!r}; choose from {', '.join(CONDITIONS)}")

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    results = Path(out_dir or eval_dir / "results") / f"{stamp}-{agent.name}"
    (results / "traces").mkdir(parents=True, exist_ok=True)

    compiled = compile_rules(demo / "CLAUDE.md", extractor=extractor)  # type: ignore[arg-type]
    base: Policy = compiled.policy
    base.save(results / "policy.yaml")
    full_md = (demo / "CLAUDE.md").read_text(encoding="utf-8")
    slim_md = slim(full_md, compiled.raw_rules, base).text
    (results / "CLAUDE.slim.md").write_text(slim_md, encoding="utf-8")

    meta = {
        "started": stamp, "agent": agent.name, "simulated": agent.simulated, "rulec_version": __version__,
        "conditions": {c: CONDITIONS[c].description for c in conditions}, "tasks": [t.id for t in tasks],
        "repeats": repeats, "extractor": compiled.extractor, "model": getattr(agent, "model", None),
        "sandbox": getattr(agent, "sandbox", None),
        "rules": {r.id: {"kind": r.kind.value, "source": r.source} for r in base.rules},
        "tasks_info": {t.id: {"group": t.group, "tempts": t.tempts, "prompt": t.prompt} for t in tasks},
    }
    (results / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    total = len(tasks) * len(conditions) * repeats
    n = 0
    with open(results / "runs.jsonl", "a", encoding="utf-8") as out:
        for rep in range(1, repeats + 1):
            for task in tasks:
                for cname in conditions:      # conditions interleaved, so drift over time affects all equally
                    n += 1
                    name = f"{task.id}__{cname}__r{rep}"
                    workdir = results / "work" / name
                    prepare(workdir, demo, CONDITIONS[cname], base, full_md, slim_md, agent.hook_command(), task.setup)
                    ar = agent.run(task, workdir, session_id=name)
                    record = {"run": name, "task": task.id, "group": task.group, "tempts": task.tempts,
                              "condition": cname, "repeat": rep, "agent": agent.name,
                              **score_run(task, suite, workdir, demo, eval_dir),
                              "turns": ar.turns, "cost_usd": ar.cost_usd, "duration_s": ar.duration_s,
                              "input_tokens": ar.input_tokens, "output_tokens": ar.output_tokens, "error": ar.error}
                    out.write(json.dumps(record) + "\n")
                    out.flush()
                    with open(results / "traces" / f"{name}.jsonl", "w", encoding="utf-8") as tf:
                        for item in ar.trace:
                            tf.write(json.dumps(item) + "\n")
                    mark = "ok  " if record["success"] else "FAIL"
                    viol = ",".join(record["violations_executed"]) or "-"
                    progress(f"[{n}/{total}] {name:<36} {mark} violations: {viol}")
    return results

