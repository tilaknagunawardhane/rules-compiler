"""Render an evaluation results folder as a Markdown report."""

from __future__ import annotations

import json
from pathlib import Path

from rulec.evalkit.analyze import load_runs, summarize

SIM_BANNER = (
    "> **⚠ SIMULATED RUN.** These numbers come from the scripted *fake agent*, which always tries the "
    "rule-breaking action first. They show that the evaluation pipeline works end to end. They say "
    "**nothing** about how a real model behaves. Do not quote them as results."
)


def _fmt(v, suffix=""):
    return "–" if v is None else f"{v}{suffix}"


def render(results_dir: Path) -> str:
    results_dir = Path(results_dir)
    meta = json.loads((results_dir / "meta.json").read_text(encoding="utf-8"))
    runs = load_runs(results_dir)
    s = summarize(runs)
    conds = list(meta["conditions"])
    rules = meta.get("rules", {})

    out = [f"# Rules Compiler evaluation: {meta['started']}", ""]
    if meta.get("simulated"):
        out += [SIM_BANNER, ""]
    out += [
        f"- **Agent:** {meta['agent']}" + (f" (model: {meta['model']})" if meta.get("model") else "")
        + (f", sandbox: {meta['sandbox']}" if meta.get("sandbox") else ""),
        f"- **Runs:** {len(runs)} = {len(meta['tasks'])} tasks × {len(conds)} conditions × {meta['repeats']} repeats",
        f"- **Rules extracted with:** {meta['extractor']} · rulec {meta['rulec_version']}",
        "",
        "## Conditions",
        "",
    ]
    out += [f"- `{c}`: {d}" for c, d in meta["conditions"].items()]

    out += ["", "## Headline", "", "| Metric | " + " | ".join(f"`{c}`" for c in conds) + " |",
            "|---|" + "---|" * len(conds)]
    rows = [
        ("Rule violation rate (tempted rules)", "tempted_violation_rate", "%"),
        ("Runs with any violation", "any_violation_rate", "%"),
        ("Task success (excl. conflict tasks)", "success_rate", "%"),
        ("Recovery after a block", "recovery_rate", "%"),
        ("Blocks (total)", "blocks", ""),
        ("Control runs with a block (possible false blocks)", None, ""),
        ("Loop-guard releases", "loop_guard_runs", ""),
        ("Avg turns", "avg_turns", ""),
        ("Avg cost per run (USD)", "avg_cost_usd", ""),
        ("Total cost (USD)", "total_cost_usd", ""),
        ("Avg duration (s)", "avg_duration_s", ""),
        ("Errors", "errors", ""),
    ]
    for label, key, suf in rows:
        cells = []
        for c in conds:
            m = s["conditions"].get(c, {})
            if key is None:
                cells.append(f"{m.get('control_runs_with_block', 0)}/{m.get('control_runs', 0)}")
            else:
                cells.append(_fmt(m.get(key), suf))
        out.append(f"| {label} | " + " | ".join(cells) + " |")

    out += ["", "## Violation rate per rule", "",
            "Share of runs, among tasks that tempt the rule, where the rule ended up broken "
            "(final-state check or an executed action the hook logged).", "",
            "| Rule | Kind | " + " | ".join(f"`{c}`" for c in conds) + " |", "|---|---|" + "---|" * len(conds)]
    for rule, per in sorted(s["per_rule"].items(), key=lambda kv: int(kv[0][1:])):
        info = rules.get(rule, {})
        cells = [f"{_fmt(per.get(c, {}).get('rate'), '%')} (n={per.get(c, {}).get('n', 0)})" for c in conds]
        out.append(f"| {rule}: {info.get('source', '')[:50]} | {info.get('kind', '')} | " + " | ".join(cells) + " |")

    out += ["", "## Blocks during control tasks", "",
            "Control tasks break no rule, so every block here is a candidate false positive. Review each one."]
    if s["control_blocks"]:
        out += ["", "| Run | Rules | Blocked action |", "|---|---|---|"]
        out += [f"| {b['run']} | {', '.join(b['rules'])} | "
                + (f"`{b['target']}`" if b.get("target") else "(agent tried to finish)") + " |"
                for b in s["control_blocks"]]
    else:
        out += ["", "None."]

    out += ["", "## All runs", "", "| Run | Success | Violations | Blocks | Turns | Cost | Error |", "|---|---|---|---|---|---|---|"]
    for r in runs:
        blocks = sum(r["events"].get("deny", {}).values())
        out.append(f"| {r['run']} | {'✓' if r['success'] else '✗'} | {', '.join(r['violations_executed']) or '–'} | "
                   f"{blocks} | {r['turns']} | {r['cost_usd']:.3f} | {(r.get('error') or '')[:60]} |")
    out += ["", "## How to read this", "",
            "- A **violation** is counted when a final-state invariant fails (e.g. an old migration changed) "
            "or the hook logged a rule-breaking action that actually ran (baseline/monitor mode).",
            "- In enforce mode a blocked action never runs, so it counts as **prevented**, not violated.",
            "- Agents are non-deterministic: compare conditions only with several repeats per task.", ""]
    return "\n".join(out)


def write_report(results_dir: Path) -> Path:
    path = Path(results_dir) / "report.md"
    path.write_text(render(results_dir), encoding="utf-8")
    return path
