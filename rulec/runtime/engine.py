"""Policy engine: decide what to do with one hook event.

`evaluate` is a pure function of (policy, event, state). Loading and saving
state is the hook's job, which keeps the engine easy to test.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from rulec.ir import Policy, Rule, RuleKind
from rulec.runtime.events import HookEvent
from rulec.runtime.matchers import matches
from rulec.runtime.state import SessionState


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
    notes: list[str] = field(default_factory=list)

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
        if self.event in ("PostToolUse", "PostToolUseFailure"):
            return "feedback"
        return "deny"

    def message(self) -> str:
        return "\n".join(v.format() for v in self.violations)


def _violation(rule: Rule) -> Violation:
    return Violation(rule.id, rule.kind.value, rule.source, rule.message)


def evaluate(policy: Policy, event: HookEvent, state: SessionState | None = None) -> Decision:
    state = state or SessionState(session_id=event.session_id)
    decision = Decision(event=event.event, mode=policy.mode)

    if event.event == "PreToolUse":
        for rule in policy.active(RuleKind.BLOCK):
            if rule.trigger and matches(rule.trigger, event):
                decision.violations.append(_violation(rule))
        for rule in policy.active(RuleKind.GATE):
            if rule.stage != "pre_tool" or not rule.trigger or not rule.requires:
                continue
            if matches(rule.trigger, event) and not state.satisfies(rule.requires):
                decision.violations.append(_violation(rule))

    elif event.event in ("PostToolUse", "PostToolUseFailure"):
        for rule in policy.active(RuleKind.CHECK):
            if rule.trigger and matches(rule.trigger, event):
                decision.violations.append(_violation(rule))

    elif event.event == "Stop":
        for rule in policy.active(RuleKind.GATE):
            if rule.stage == "stop" and rule.requires and not state.satisfies(rule.requires):
                decision.violations.append(_violation(rule))
        # Loop guard: never trap the agent forever.
        if decision.violations and state.stop_blocks >= policy.max_stop_blocks:
            ids = ", ".join(v.rule_id for v in decision.violations)
            decision.notes.append(f"loop guard: allowed stop after {state.stop_blocks} blocks ({ids} unmet)")
            decision.violations.clear()

    return decision
