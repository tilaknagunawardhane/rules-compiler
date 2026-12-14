"""Produce a slimmed rules file: rules now enforced by hooks are removed.

Why: every rule in CLAUDE.md costs tokens in every session and competes for
the model's attention. Once a rule is enforced by a hook, keeping it in the
prompt mostly adds noise; the hook's message teaches the agent when it matters.
Advisory and ambiguous rules stay. Sections left empty are dropped.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from rulec.ir import Policy
from rulec.parser import RawRule
from rulec.samples import estimate_tokens

_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+")
_FENCE = re.compile(r"^\s*(```|~~~)")


@dataclass
class SlimResult:
    text: str
    removed: list[str] = field(default_factory=list)
    kept_inline: list[str] = field(default_factory=list)   # prose rules we couldn't cut cleanly
    tokens_before: int = 0
    tokens_after: int = 0

    @property
    def saved_pct(self) -> int:
        return round(100 * (self.tokens_before - self.tokens_after) / self.tokens_before) if self.tokens_before else 0


def _drop_empty_sections(lines: list[str]) -> list[str]:
    out = list(lines)
    in_fence = False
    headings: list[tuple[int, int]] = []   # (index, level)
    for i, line in enumerate(out):
        if _FENCE.match(line):
            in_fence = not in_fence
        m = None if in_fence else _HEADING.match(line)
        if m:
            headings.append((i, len(m.group(1))))
    drop: set[int] = set()
    # bottom-up, so a child section is decided before its parent
    for n in reversed(range(len(headings))):
        i, level = headings[n]
        if level == 1:
            continue                        # never drop the document title
        end = next((j for j, lvl in headings[n + 1:] if lvl <= level), len(out))
        if not any(out[k].strip() for k in range(i + 1, end) if k not in drop):
            drop.add(i)
    return [line for i, line in enumerate(out) if i not in drop]


def _collapse_blank(lines: list[str]) -> list[str]:
    out: list[str] = []
    for line in lines:
        if not line.strip() and (not out or not out[-1].strip()):
            continue
        out.append(line)
    while out and not out[-1].strip():
        out.pop()
    return out


def slim(markdown: str, raw: list[RawRule], policy: Policy, summary: bool = False) -> SlimResult:
    enforced = {r.id for r in policy.rules if r.enforceable and r.enabled}
    lines = markdown.splitlines()
    remove: set[int] = set()
    result = SlimResult(text="")

    for r in raw:
        if r.id not in enforced:
            continue
        if r.is_bullet and r.line:
            remove.update(range(r.line - 1, (r.line_end or r.line)))
            result.removed.append(r.id)
        else:
            idx = r.line - 1
            if 0 <= idx < len(lines) and r.text in lines[idx]:
                lines[idx] = lines[idx].replace(r.text, "").strip()
                result.removed.append(r.id)
            else:
                result.kept_inline.append(r.id)

    kept = [line for i, line in enumerate(lines) if i not in remove]
    kept = _collapse_blank(_drop_empty_sections(kept))

    note = f"<!-- rulec: {len(result.removed)} rules are enforced by hooks (.rulec/policy.yaml) and were removed from this file. -->"
    insert_at = 1 if kept and kept[0].startswith("# ") else 0
    block = [note]
    if summary and result.removed:
        by_id = {r.id: r for r in raw}
        block += ["", "## Enforced automatically", "Hooks enforce these; if you break one you'll get a message saying what to do:"]
        block += [f"- {by_id[i].text}" for i in result.removed]
    kept[insert_at:insert_at] = ([""] if insert_at else []) + block + [""]

    result.text = "\n".join(_collapse_blank(kept)) + "\n"
    result.tokens_before = estimate_tokens(markdown)
    result.tokens_after = estimate_tokens(result.text)
    return result
