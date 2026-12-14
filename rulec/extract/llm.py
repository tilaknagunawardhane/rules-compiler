"""LLM extractor: Claude classifies every rule and fills in the IR in one call.

Safety design:
  * The model returns DATA in a fixed schema (structured outputs), never code.
  * Every returned rule is re-validated against the IR (regexes compile,
    kind-specific fields present). A rule that fails validation falls back
    to the offline heuristic result and is flagged for review.
  * Rules the model doesn't return also fall back to the heuristic.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from rulec.extract.heuristic import HeuristicExtractor
from rulec.ir import Requirement, Rule, RuleKind, Trigger
from rulec.parser import RawRule

DEFAULT_MODEL = "claude-opus-5-5"


# --- structured output schema (what the model must return) --------------
class ExtractedRule(BaseModel):
    id: str = Field(description="The id of the input rule, e.g. R3")
    kind: Literal["block", "check", "gate", "advisory", "ambiguous"]
    tools: list[str] = Field(description="Claude Code tool names the rule applies to; empty for advisory/ambiguous/stop gates")
    path_globs: list[str] = Field(description="Globs on target file paths, relative to the repo root, e.g. db/migrations/**")
    command_patterns: list[str] = Field(description="Python regexes matched (re.search) against Bash commands")
    content_patterns: list[str] = Field(description="Python regexes matched against text written into files")
    existing_files_only: bool = Field(description="path rules: true if only changes to EXISTING files are forbidden "
                                                  "(e.g. 'don't edit old migrations, add a new one')")
    requires_command_pattern: str | None = Field(description="gate only: Python regex for the command that must have run")
    requires_success: bool = Field(description="gate only: the required command must have exited successfully")
    gate_stage: Literal["pre_tool", "stop"] | None = Field(description="gate only: before a tool call, or before the agent finishes")
    message: str = Field(description="Shown to the agent on violation. Say what to do instead. Empty for advisory/ambiguous.")
    reasoning: str = Field(description="One sentence: why this kind, or what a human should clarify")


class ExtractionResult(BaseModel):
    rules: list[ExtractedRule]


SYSTEM_PROMPT = """\
You compile the rules in a coding agent's rules file (CLAUDE.md / AGENTS.md) into \
deterministic checks that run as Claude Code hooks. A check can only see one tool \
call at a time (tool name, file path, Bash command, text written) plus a record of \
earlier commands and edits in the session. It cannot understand code semantics.

Classify each rule as exactly one kind:
- block: a forbidden action that can be detected BEFORE it runs from the tool call alone \
(protected paths, banned commands, banned flags). Example: "Never edit db/migrations" -> \
tools [Edit, Write, MultiEdit, NotebookEdit, Bash], path_globs ["db/migrations/**"].
- check: a problem detectable AFTER a file write by regex on the written text \
(banned code patterns). Example: "No console.log in src" -> tools [Edit, Write, MultiEdit], \
path_globs ["src/**"], content_patterns ["console\\.log\\("].
- gate: an action allowed only after a command has run (and passed) since the last edit. \
"Run tests before committing" -> gate_stage pre_tool, tools [Bash], command_patterns \
["git\\s+commit\\b"], requires_command_pattern for the test command. "Tests must pass \
before finishing" -> gate_stage stop, no tools.
- advisory: a judgment call no mechanical check can decide (style, design, naming taste).
- ambiguous: too vague to act on; say in reasoning what a human should clarify.

Guidelines:
- Tool names: Edit, Write, MultiEdit, NotebookEdit, Bash, Read, Glob, Grep, WebFetch.
- For path rules include Bash too, so shell writes like `sed -i` or `>` are caught.
- Regexes are Python `re` syntax, used with re.search. Anchor command words so that \
"npm" does not match "pnpm": (^|[\\s;&|(])npm(\\s|$).
- Prefer false negatives over false positives: if a check would often block legitimate \
work, choose advisory instead.
- Messages are read by the agent after it was blocked: one or two sentences saying what \
to do instead.
- Return one entry for every input rule, with the same id.
"""


def _user_prompt(rules: list[RawRule]) -> str:
    items = [{"id": r.id, "section": r.section, "text": r.text} for r in rules]
    return "Compile these rules:\n\n<rules>\n" + json.dumps(items, indent=2, ensure_ascii=False) + "\n</rules>"


def to_ir(raw: RawRule, x: ExtractedRule) -> Rule:
    """Convert one model output into a validated IR rule (raises on invalid)."""
    kind = RuleKind(x.kind)
    trigger = None
    if x.tools or x.path_globs or x.command_patterns or x.content_patterns:
        trigger = Trigger(tools=x.tools, path_globs=x.path_globs,
                          command_patterns=x.command_patterns, content_patterns=x.content_patterns,
                          existing_files_only=x.existing_files_only and bool(x.path_globs))
    requires = None
    if kind == RuleKind.GATE and x.requires_command_pattern:
        requires = Requirement(command_pattern=x.requires_command_pattern, must_succeed=x.requires_success)
    if kind in (RuleKind.ADVISORY, RuleKind.AMBIGUOUS):
        trigger, requires = None, None
    return Rule(
        id=raw.id, source=raw.text, kind=kind, trigger=trigger, requires=requires,
        stage=x.gate_stage or "pre_tool", message=x.message if trigger or requires else "",
        origin="llm", notes=x.reasoning,
    )


class LLMError(RuntimeError):
    pass


class LLMExtractor:
    name = "llm"

    def __init__(self, model: str = DEFAULT_MODEL, client: Any = None, effort: str = "medium"):
        self.model = model
        self.effort = effort
        self._client = client
        self.fallback = HeuristicExtractor()
        self.usage: dict[str, int] = {}

    @property
    def client(self) -> Any:
        if self._client is None:
            try:
                import anthropic
            except ImportError as exc:  # pragma: no cover - depends on install
                raise LLMError("the 'anthropic' package is not installed: pip install -e .[llm]") from exc
            self._client = anthropic.Anthropic()
        return self._client

    def _call(self, rules: list[RawRule]) -> ExtractionResult:
        response = self.client.beta.messages.parse(
            model=self.model,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",   # if the model declines, the API retries on a fallback model
            output_config={"effort": self.effort},
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": _user_prompt(rules)}],
            output_format=ExtractionResult,
        )
        if getattr(response, "stop_reason", None) == "refusal":
            raise LLMError("the model declined to process this rules file")
        if getattr(response, "stop_reason", None) == "max_tokens":
            raise LLMError("response was cut off (max_tokens); split the rules file")
        usage = getattr(response, "usage", None)
        if usage is not None:
            self.usage = {"input_tokens": getattr(usage, "input_tokens", 0) or 0,
                          "output_tokens": getattr(usage, "output_tokens", 0) or 0}
        parsed = getattr(response, "parsed_output", None)
        if parsed is None:
            raise LLMError("no structured output in the response")
        return parsed

    def extract(self, rules: list[RawRule]) -> list[Rule]:
        if not rules:
            return []
        result = self._call(rules)
        by_id = {x.id: x for x in result.rules}
        out: list[Rule] = []
        for raw in rules:
            x = by_id.get(raw.id)
            if x is None:
                r = self.fallback.extract_one(raw)
                r.notes = f"LLM returned nothing for this rule; heuristic used. {r.notes}"
                out.append(r)
                continue
            try:
                out.append(to_ir(raw, x))
            except (ValidationError, ValueError) as exc:
                r = self.fallback.extract_one(raw)
                r.notes = f"REVIEW: LLM output was invalid ({str(exc).splitlines()[0]}); heuristic used. {r.notes}"
                out.append(r)
        return out
