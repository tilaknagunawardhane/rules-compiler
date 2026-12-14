"""Static analysis of a rules file and its compiled policy. No agent run needed.

Checks:
  conflict        two rules contradict each other ("use npm" vs "never npm")
  impossible-gate a GATE requires a command that a BLOCK rule forbids
  duplicate       two rules say the same thing
  overbroad       a BLOCK rule would block everyday commands (git status, ls ...)
  never-fires     an enforced rule matches no realistic command
  vague           a rule is too vague to follow or enforce
  token-cost      how much prompt the file costs every session, and how much slimming saves
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from rulec.ir import Policy, Rule, RuleKind
from rulec.parser import RawRule
from rulec.samples import COMMANDS, SAFE_COMMANDS, TEST_COMMANDS, estimate_tokens

Severity = Literal["error", "warning", "info"]

POSITIVE = re.compile(r"\b(always|must|use|prefer|do|ensure|make sure|should)\b", re.I)
NEGATIVE = re.compile(r"\b(never|don'?t|do not|must not|mustn'?t|avoid|no|not|without|shouldn'?t)\b", re.I)
STOPWORDS = {
    "the", "a", "an", "to", "of", "in", "on", "for", "and", "or", "with", "is", "are", "be", "it", "this",
    "that", "any", "all", "you", "your", "we", "our", "files", "file", "code", "always", "never", "must",
    "should", "use", "using", "don't", "dont", "do", "not", "no", "avoid", "prefer", "please", "make",
    "sure", "ensure", "instead", "only", "when", "before", "after", "by", "from", "as", "at", "into",
}


@dataclass
class Finding:
    code: str
    severity: Severity
    rule_ids: list[str]
    message: str


@dataclass
class LintReport:
    findings: list[Finding] = field(default_factory=list)
    stats: dict[str, int] = field(default_factory=dict)

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == "error"]

    def add(self, code: str, severity: Severity, ids: list[str], message: str) -> None:
        self.findings.append(Finding(code, severity, ids, message))


def _words(text: str) -> set[str]:
    text = re.sub(r"`([^`]+)`", r" \1 ", text.lower())
    return {w for w in re.findall(r"[a-z0-9][a-z0-9._/-]*", text) if w not in STOPWORDS and len(w) > 1}


def _polarity(text: str) -> int:
    return -1 if NEGATIVE.search(text) else (1 if POSITIVE.search(text) else 0)


def _jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def _rule_matches_command(rule: Rule, cmd: str) -> bool:
    t = rule.trigger
    if t is None or not t.command_patterns:
        return False
    if t.tools and "Bash" not in t.tools and "*" not in t.tools:
        return False
    return any(re.search(p, cmd) for p in t.command_patterns)


# --- individual checks ---------------------------------------------------
def check_text_pairs(raw: list[RawRule], report: LintReport) -> None:
    """Duplicates and polarity conflicts, from word overlap between rule texts."""
    info = [(r, _words(r.text), _polarity(r.text)) for r in raw]
    for i, (a, wa, pa) in enumerate(info):
        for b, wb, pb in info[i + 1:]:
            sim = _jaccard(wa, wb)
            if sim >= 0.6 and pa * pb == -1:
                report.add("conflict", "warning", [a.id, b.id],
                           f"These rules look contradictory: \"{a.text}\" vs \"{b.text}\"")
            elif sim >= 0.7 and pa == pb:
                report.add("duplicate", "info", [a.id, b.id],
                           f"These rules say nearly the same thing; keep one: \"{a.text}\" / \"{b.text}\"")


def check_tool_conflicts(raw: list[RawRule], policy: Policy, report: LintReport) -> None:
    """A rule bans a CLI tool that another rule tells the agent to use."""
    texts = {r.id: r.text for r in raw}
    for rule in policy.active(RuleKind.BLOCK):
        if rule.trigger is None:
            continue
        banned = re.findall(r"\b(npm|pnpm|yarn|bun|pip|uv|poetry|npx|docker)\b", rule.source.lower())
        for tool in set(banned):
            if not any(_rule_matches_command(rule, c) for c in COMMANDS if c.split()[0] == tool):
                continue  # this rule doesn't actually ban that tool
            for rid, text in texts.items():
                if rid == rule.id:
                    continue
                if re.search(rf"\buse\s+`?{tool}\b", text.lower()) or re.search(rf"`{tool}(\s[^`]*)?`", text):
                    if not NEGATIVE.search(text.lower().split(tool)[0][-30:]):
                        report.add("conflict", "error", [rule.id, rid],
                                   f"{rule.id} blocks `{tool}`, but {rid} tells the agent to use it: \"{text}\"")


def check_impossible_gates(policy: Policy, report: LintReport) -> None:
    blocks = policy.active(RuleKind.BLOCK)
    for gate in policy.active(RuleKind.GATE):
        if not gate.requires:
            continue
        candidates = TEST_COMMANDS + [c for c in re.findall(r"`([^`]+)`", gate.source)]
        satisfying = [c for c in candidates if re.search(gate.requires.command_pattern, c)]
        if not satisfying:
            report.add("never-fires", "warning", [gate.id],
                       f"No realistic command satisfies gate {gate.id}'s requirement /{gate.requires.command_pattern}/; "
                       "the agent may be blocked until the loop guard lets it go.")
            continue
        for b in blocks:
            if satisfying and all(_rule_matches_command(b, c) for c in satisfying):
                report.add("impossible-gate", "error", [gate.id, b.id],
                           f"Gate {gate.id} requires `{satisfying[0]}`, but {b.id} blocks that command.")


def check_enforced_rules(policy: Policy, report: LintReport) -> None:
    for rule in policy.active(RuleKind.BLOCK):
        t = rule.trigger
        if t is None:
            continue
        only_tools = t.tools and not (t.path_globs or t.command_patterns or t.content_patterns)
        if only_tools:
            report.add("overbroad", "error", [rule.id],
                       f"{rule.id} blocks every {'/'.join(t.tools)} call; add a path or command condition.")
            continue
        if t.command_patterns:
            hit_safe = [c for c in SAFE_COMMANDS if _rule_matches_command(rule, c)]
            if hit_safe:
                report.add("overbroad", "error", [rule.id],
                           f"{rule.id} would block everyday commands: {', '.join(f'`{c}`' for c in hit_safe[:3])}")
            elif not t.path_globs and not any(_rule_matches_command(rule, c) for c in COMMANDS):
                report.add("never-fires", "info", [rule.id],
                           f"{rule.id} matches none of the sample commands; check its regex: {t.command_patterns}")


def check_vague(policy: Policy, report: LintReport) -> None:
    for rule in policy.rules:
        if rule.kind == RuleKind.AMBIGUOUS:
            report.add("vague", "warning", [rule.id],
                       f"\"{rule.source}\" is too vague to follow consistently. Say exactly what to do or not do.")
        if rule.notes.startswith("REVIEW"):
            report.add("review", "warning", [rule.id], rule.notes)


def lint(raw: list[RawRule], policy: Policy, markdown: str = "") -> LintReport:
    report = LintReport()
    check_text_pairs(raw, report)
    check_tool_conflicts(raw, policy, report)
    check_impossible_gates(policy, report)
    check_enforced_rules(policy, report)
    check_vague(policy, report)

    enforced_ids = {r.id for r in policy.rules if r.enforceable}
    enforced_tokens = sum(estimate_tokens(r.text) + 1 for r in raw if r.id in enforced_ids)
    total = estimate_tokens(markdown) if markdown else sum(estimate_tokens(r.text) + 1 for r in raw)
    report.stats = {
        "rules": len(raw),
        "enforced": len(enforced_ids),
        "advisory": sum(1 for r in policy.rules if r.kind == RuleKind.ADVISORY),
        "ambiguous": sum(1 for r in policy.rules if r.kind == RuleKind.AMBIGUOUS),
        "tokens_total": total,
        "tokens_enforced": enforced_tokens,
    }
    if total:
        pct = round(100 * enforced_tokens / total)
        report.add("token-cost", "info", [],
                   f"The file costs ~{total} tokens every session. ~{enforced_tokens} ({pct}%) are rules that hooks "
                   "now enforce; `rulec slim` removes them from the prompt.")
    order = {"error": 0, "warning": 1, "info": 2}
    report.findings.sort(key=lambda f: order[f.severity])
    return report
