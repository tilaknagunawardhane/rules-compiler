"""Intermediate representation (IR) for compiled rules.

The LLM front end (Phase 3) only ever produces data in this schema. The
runtime only ever reads data in this schema. Keeping a strict, validated IR in
the middle means no LLM-written code is executed at enforcement time.
"""

from __future__ import annotations

import re
from enum import Enum
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator


class RuleKind(str, Enum):
    BLOCK = "block"          # deny an action before it happens (PreToolUse)
    CHECK = "check"          # inspect an action after it happens (PostToolUse)
    GATE = "gate"            # require something to have happened first (Phase 2)
    ADVISORY = "advisory"    # judgment call, stays in the prompt
    AMBIGUOUS = "ambiguous"  # too vague to classify, needs a human


ENFORCEABLE_KINDS = {RuleKind.BLOCK, RuleKind.CHECK, RuleKind.GATE}


def _check_regexes(patterns: list[str]) -> list[str]:
    for p in patterns:
        try:
            re.compile(p)
        except re.error as exc:
            raise ValueError(f"invalid regex {p!r}: {exc}") from exc
    return patterns


class Trigger(BaseModel):
    """When a rule applies. Lists are OR'ed; different fields are AND'ed."""

    tools: list[str] = Field(default_factory=list, description="Tool names; empty means any tool")
    path_globs: list[str] = Field(default_factory=list, description="Globs on the target file path")
    command_patterns: list[str] = Field(default_factory=list, description="Regexes on Bash commands")
    content_patterns: list[str] = Field(default_factory=list, description="Regexes on written content")
    existing_files_only: bool = Field(
        default=False,
        description="Path rules: only match files that already exist (e.g. 'don't edit old migrations, add a new one')",
    )

    _validate_cmd = field_validator("command_patterns")(lambda cls, v: _check_regexes(v))
    _validate_content = field_validator("content_patterns")(lambda cls, v: _check_regexes(v))

    def is_empty(self) -> bool:
        return not (self.tools or self.path_globs or self.command_patterns or self.content_patterns)


class Requirement(BaseModel):
    """For GATE rules: a command that must have run (and succeeded) first."""

    command_pattern: str
    must_succeed: bool = True
    after: Literal["last_edit", "session_start"] = "last_edit"

    _validate = field_validator("command_pattern")(lambda cls, v: _check_regexes([v])[0])


class Rule(BaseModel):
    id: str
    source: str = Field(description="Original rule text from the rules file")
    kind: RuleKind
    trigger: Trigger | None = None
    requires: Requirement | None = None
    stage: Literal["pre_tool", "stop"] = Field(
        default="pre_tool", description="GATE only: check before a tool call or before the agent stops"
    )
    message: str = Field(default="", description="Shown to the agent on violation; should say how to comply")
    enabled: bool = True
    origin: Literal["manual", "heuristic", "llm"] = "manual"
    notes: str = Field(default="", description="Why it was classified this way / what to review")

    @model_validator(mode="after")
    def _kind_consistency(self) -> "Rule":
        k = self.kind
        if k in (RuleKind.BLOCK, RuleKind.CHECK):
            if self.trigger is None or self.trigger.is_empty():
                raise ValueError(f"rule {self.id}: {k.value} rules need a non-empty trigger")
            if not self.message:
                raise ValueError(f"rule {self.id}: {k.value} rules need a message")
        if k == RuleKind.GATE:
            if self.requires is None:
                raise ValueError(f"rule {self.id}: gate rules need 'requires'")
            if self.stage == "pre_tool" and (self.trigger is None or self.trigger.is_empty()):
                raise ValueError(f"rule {self.id}: pre_tool gate rules need a trigger")
            if not self.message:
                raise ValueError(f"rule {self.id}: gate rules need a message")
        return self

    @property
    def enforceable(self) -> bool:
        return self.kind in ENFORCEABLE_KINDS


class Policy(BaseModel):
    version: int = 1
    mode: Literal["enforce", "monitor"] = "enforce"
    max_stop_blocks: int = Field(
        default=3, ge=0, description="After this many blocked Stops in a row, let the agent stop (loop guard)"
    )
    rules: list[Rule] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_ids(self) -> "Policy":
        seen: set[str] = set()
        for r in self.rules:
            if r.id in seen:
                raise ValueError(f"duplicate rule id {r.id!r}")
            seen.add(r.id)
        return self

    def active(self, *kinds: RuleKind) -> list[Rule]:
        return [r for r in self.rules if r.enabled and (not kinds or r.kind in kinds)]

    # --- persistence ---------------------------------------------------
    @classmethod
    def load(cls, path: str | Path) -> "Policy":
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        return cls.model_validate(data)

    def dump_yaml(self) -> str:
        data = self.model_dump(mode="json", exclude_none=True, exclude_defaults=False)
        return yaml.safe_dump(data, sort_keys=False, allow_unicode=True)

    def save(self, path: str | Path) -> None:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(self.dump_yaml(), encoding="utf-8")
