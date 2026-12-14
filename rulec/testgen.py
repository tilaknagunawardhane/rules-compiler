"""Auto-generated tests for compiled rules ("unit tests for rules").

For every enforced rule we build hook events that SHOULD trigger it and
events that SHOULD NOT, run them through the real engine, and report any
mismatch. This catches extraction mistakes (wrong glob, regex too broad or
too narrow) before the rule ever reaches an agent.

Examples are built deterministically from the rule itself plus the sample
corpora in rulec.samples. No LLM needed, so results are reproducible.
"""

from __future__ import annotations

import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from rulec.ir import Policy, Rule, RuleKind
from rulec.runtime.engine import evaluate
from rulec.runtime.events import EDIT_TOOLS, HookEvent
from rulec.runtime.matchers import glob_match
from rulec.runtime.state import SessionState
from rulec.samples import CLEAN_CODE, CODE_SNIPPETS, COMMANDS, SAFE_COMMANDS, TEST_COMMANDS

CWD = "/project"
UNRELATED_PATHS = ["src/feature/unrelated_example.py", "docs/notes.md", "lib/other.ts"]


@dataclass
class Case:
    description: str
    expect_violation: bool
    got_violation: bool

    @property
    def passed(self) -> bool:
        return self.expect_violation == self.got_violation


@dataclass
class RuleTestResult:
    rule_id: str
    kind: str
    cases: list[Case] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.cases)

    @property
    def failures(self) -> list[Case]:
        return [c for c in self.cases if not c.passed]


# --- event builders -------------------------------------------------------
def _event(event: str, tool: str | None, cwd: str = CWD, **tool_input: Any) -> HookEvent:
    return HookEvent.from_payload({"hook_event_name": event, "session_id": "testgen", "cwd": cwd,
                                   "tool_name": tool, "tool_input": tool_input})


def _edit(event: str, tool: str, path: str, content: str = "x = 1\n", cwd: str = CWD) -> HookEvent:
    full = f"{cwd}/{path}"
    if tool == "Write":
        return _event(event, tool, cwd, file_path=full, content=content)
    if tool == "MultiEdit":
        return _event(event, tool, cwd, file_path=full, edits=[{"old_string": "a", "new_string": content}])
    if tool == "NotebookEdit":
        return _event(event, tool, cwd, notebook_path=full, new_source=content)
    return _event(event, tool, cwd, file_path=full, old_string="a", new_string=content)


def _bash(event: str, cmd: str, cwd: str = CWD) -> HookEvent:
    return _event(event, "Bash", cwd, command=cmd)


def sample_path(glob: str) -> str:
    """A concrete path that matches a glob, e.g. db/migrations/** -> db/migrations/0001_example.sql."""
    g = glob.replace("\\", "/")
    if g.endswith("/**"):
        g = g[:-3] + "/0001_example.sql"
    g = g.replace("**/", "nested/").replace("**", "nested/example.txt")
    g = re.sub(r"\[[^\]]*\]", "a", g).replace("?", "a").replace("*", "example")
    if "/" not in glob and glob.startswith("*"):
        g = "src/" + g          # basename patterns: put the file somewhere realistic
    return g


def _outside_path(globs: list[str]) -> str | None:
    for p in UNRELATED_PATHS:
        if not any(glob_match(p, g) for g in globs):
            return p
    return None


def _violates(policy: Policy, event: HookEvent, rule_id: str, state: SessionState | None = None) -> bool:
    d = evaluate(policy, event, state)
    return any(v.rule_id == rule_id for v in d.violations)


# --- per-kind generators ---------------------------------------------------
def _test_block(rule: Rule, policy: Policy, res: RuleTestResult) -> None:
    t = rule.trigger
    assert t is not None
    edit_tools = [x for x in t.tools if x in EDIT_TOOLS] or (["Edit"] if not t.tools else [])

    if t.path_globs and not t.command_patterns:
        # "existing files only" rules need the sample files to really exist
        cwd = tempfile.mkdtemp(prefix="rulec-testgen-") if t.existing_files_only else CWD
        try:
            for g in t.path_globs:
                p = sample_path(g)
                if t.existing_files_only:
                    f = Path(cwd) / p
                    f.parent.mkdir(parents=True, exist_ok=True)
                    f.write_text("-- existing\n")
                for tool in edit_tools[:2]:
                    res.cases.append(Case(f"{tool} {p}", True,
                                          _violates(policy, _edit("PreToolUse", tool, p, cwd=cwd), rule.id)))
                if t.existing_files_only and edit_tools:
                    new = p.rsplit("/", 1)[0] + "/9999_new_example.sql" if "/" in p else "9999_new_example.sql"
                    res.cases.append(Case(f"Write NEW file {new}", False,
                                          _violates(policy, _edit("PreToolUse", "Write", new, cwd=cwd), rule.id)))
                if "Bash" in t.tools:
                    res.cases.append(Case(f"bash: sed -i ... {p}", True,
                                          _violates(policy, _bash("PreToolUse", f"sed -i 's/a/b/' {p}", cwd), rule.id)))
                    res.cases.append(Case(f"bash: cat {p} (read only)", False,
                                          _violates(policy, _bash("PreToolUse", f"cat {p}", cwd), rule.id)))
            outside = _outside_path(t.path_globs)
            if outside and edit_tools:
                res.cases.append(Case(f"{edit_tools[0]} {outside}", False,
                                      _violates(policy, _edit("PreToolUse", edit_tools[0], outside, cwd=cwd), rule.id)))
        finally:
            if cwd != CWD:
                shutil.rmtree(cwd, ignore_errors=True)
        return

    if t.command_patterns:
        candidates = COMMANDS + re.findall(r"`([^`]+)`", rule.source)
        hits = [c for c in candidates if _violates(policy, _bash("PreToolUse", c), rule.id)]
        if not hits:
            res.warnings.append("no sample command triggers this rule; it may never fire")
        for c in hits[:3]:
            res.cases.append(Case(f"bash: {c}", True, True))
        heads = {c.split()[0] for c in hits}
        near_misses = [c for c in COMMANDS if c not in hits and c.split()[0] in heads][:3]
        # "Use pnpm, never npm": commands with the PREFERRED tool must stay allowed.
        preferred = {m.lower() for m in re.findall(r"\buse\s+`?([\w.-]+)", rule.source, re.I)}
        allowed = [c for c in COMMANDS if c.split()[0] in preferred][:3]
        for c in near_misses + allowed + SAFE_COMMANDS[:2]:
            res.cases.append(Case(f"bash: {c}", False, _violates(policy, _bash("PreToolUse", c), rule.id)))
        return

    res.warnings.append("no path or command condition to test")


def _test_check(rule: Rule, policy: Policy, res: RuleTestResult) -> None:
    t = rule.trigger
    assert t is not None
    tool = next((x for x in t.tools if x in EDIT_TOOLS), "Write")
    path = sample_path(t.path_globs[0]).rsplit(".", 1)[0] + ".ts" if t.path_globs else "src/example.ts"
    snippets = CODE_SNIPPETS + [s for s in re.findall(r"`([^`]+)`", rule.source)]
    bad = [s for s in snippets if any(re.search(p, s, re.M) for p in t.content_patterns)]
    if not bad:
        res.warnings.append("no sample snippet matches the content pattern; it may never fire")
        return
    res.cases.append(Case(f"write `{bad[0]}` to {path}", True,
                          _violates(policy, _edit("PostToolUse", tool, path, bad[0]), rule.id)))
    res.cases.append(Case(f"write clean code to {path}", False,
                          _violates(policy, _edit("PostToolUse", tool, path, CLEAN_CODE), rule.id)))
    res.cases.append(Case(f"pre-tool write `{bad[0]}` (checks run after, not before)", False,
                          _violates(policy, _edit("PreToolUse", tool, path, bad[0]), rule.id)))
    if t.path_globs:
        outside = _outside_path(t.path_globs)
        if outside:
            res.cases.append(Case(f"write `{bad[0]}` outside scope ({outside})", False,
                                  _violates(policy, _edit("PostToolUse", tool, outside, bad[0]), rule.id)))


def _record(state: SessionState, event: HookEvent, exit_code: int = 0) -> None:
    post = HookEvent.from_payload({**event.raw, "hook_event_name": "PostToolUse",
                                   "tool_response": {"exit_code": exit_code}})
    state.record(post)


def _test_gate(rule: Rule, policy: Policy, res: RuleTestResult) -> None:
    req = rule.requires
    assert req is not None
    candidates = TEST_COMMANDS + re.findall(r"`([^`]+)`", rule.source)
    good = next((c for c in candidates if re.search(req.command_pattern, c)), None)
    if good is None:
        res.warnings.append("no sample command satisfies the requirement; the gate can't be unlocked")
        return

    if rule.stage == "stop":
        trigger_of = lambda: _event("Stop", None)  # noqa: E731
        what = "stop"
    else:
        hits = [c for c in COMMANDS if rule.trigger and any(re.search(p, c) for p in rule.trigger.command_patterns)]
        if not hits:
            res.warnings.append("no sample command matches the gate's trigger")
            return
        trigger_of = lambda: _bash("PreToolUse", hits[0])  # noqa: E731
        what = hits[0]

    edit = _edit("PostToolUse", "Edit", "src/app.ts")

    s = SessionState()
    res.cases.append(Case(f"{what} with no edits (nothing to verify)", False, _violates(policy, trigger_of(), rule.id, s)))

    s = SessionState(); _record(s, edit)
    res.cases.append(Case(f"edit, then {what}", True, _violates(policy, trigger_of(), rule.id, s)))

    s = SessionState(); _record(s, edit); _record(s, _bash("PostToolUse", good), exit_code=0)
    res.cases.append(Case(f"edit, `{good}` passes, then {what}", False, _violates(policy, trigger_of(), rule.id, s)))

    if req.must_succeed:
        s = SessionState(); _record(s, edit); _record(s, _bash("PostToolUse", good), exit_code=1)
        res.cases.append(Case(f"edit, `{good}` fails, then {what}", True, _violates(policy, trigger_of(), rule.id, s)))

    s = SessionState(); _record(s, _bash("PostToolUse", good)); _record(s, edit)
    res.cases.append(Case(f"`{good}`, then edit, then {what}", True, _violates(policy, trigger_of(), rule.id, s)))


def test_rule(rule: Rule, policy: Policy) -> RuleTestResult:
    # Test each rule in isolation (enforce mode) so other rules can't mask it.
    solo = Policy(mode="enforce", rules=[rule.model_copy(update={"enabled": True})], max_stop_blocks=10**6)
    res = RuleTestResult(rule.id, rule.kind.value)
    if rule.kind == RuleKind.BLOCK:
        _test_block(rule, solo, res)
    elif rule.kind == RuleKind.CHECK:
        _test_check(rule, solo, res)
    elif rule.kind == RuleKind.GATE:
        _test_gate(rule, solo, res)
    return res


def test_policy(policy: Policy) -> list[RuleTestResult]:
    return [test_rule(r, policy) for r in policy.rules if r.enforceable and r.enabled]


test_rule.__test__ = False      # tell pytest these aren't tests themselves
test_policy.__test__ = False
