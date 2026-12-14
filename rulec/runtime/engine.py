"""Policy engine: decide what to do with one hook event."""

from __future__ import annotations

from dataclasses import dataclass, field

from rulec.ir import Policy, Rule, RuleKind
from rulec.runtime.events import HookEvent
from rulec.runtime.matchers import matches


@dataclass
class Violation:
    rule_id: str
    kind: str
    source: str
    message: str

    def format(self) -> str:
        return f'[rulec] Rule {self.rule_id} ("{self.source}"): {self.message}'


@dataclass
class Decision:
    event: str
    mode: str
    violations: list[Violation] = field(default_factory=list)

    @property
    def violated(self) -> bool:
        return bool(self.violations)

    @property
    def action(self) -> str:
        """allow | deny (pre-tool / stop) | feedback (post-tool) | log (monitor)."""
        if not self.violations:
            return "allow"
        if self.mode == "monitor":
            return "log"
        if self.event == "PostToolUse":
            return "feedback"
        return "deny"

    def message(self) -> str:
        return "\n".join(v.format() for v in self.violations)


def _violation(rule: Rule) -> Violation:
    return Violation(rule.id, rule.kind.value, rule.source, rule.message)


def evaluate(policy: Policy, event: HookEvent) -> Decision:
    decision = Decision(event=event.event, mode=policy.mode)

    if event.event == "PreToolUse":
        for rule in policy.active(RuleKind.BLOCK):
            if rule.trigger and matches(rule.trigger, event):
                decision.violations.append(_violation(rule))

    elif event.event == "PostToolUse":
        for rule in policy.active(RuleKind.CHECK):
            if rule.trigger and matches(rule.trigger, event):
                decision.violations.append(_violation(rule))

    # GATE rules (PreToolUse with requirements, and Stop) arrive in Phase 2.
    return decision
