"""Split a markdown rules file (CLAUDE.md / AGENTS.md / .cursorrules) into rules.

What counts as a rule:
  * every top-level bullet or numbered item (nested bullets are folded into
    their parent, because they usually add detail to it)
  * prose sentences outside lists that read like instructions
    (contain always / never / must / don't / ...)
Skipped: headings, fenced code blocks, HTML comments, blank lines.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

_BULLET = re.compile(r"^(?P<indent>\s*)(?:[-*+]|\d+[.)])\s+(?P<text>.+)$")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(?P<text>.+?)\s*#*\s*$")
_FENCE = re.compile(r"^\s*(```|~~~)")
_DIRECTIVE = re.compile(
    r"\b(always|never|must|mustn't|should|shouldn't|don't|do not|avoid|prefer|only|use|make sure|ensure)\b",
    re.IGNORECASE,
)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z`])")


@dataclass
class RawRule:
    id: str
    text: str
    section: str = ""
    line: int = 0          # first line (1-based)
    line_end: int = 0      # last line, inclusive (bullets can span several lines)
    is_bullet: bool = True # False = a sentence inside a prose paragraph


def _clean(text: str) -> str:
    text = re.sub(r"^\[[ xX]\]\s+", "", text)          # task-list checkbox
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)          # bold
    text = re.sub(r"(?<!\w)__(.+?)__(?!\w)", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def parse_rules(markdown: str) -> list[RawRule]:
    items: list[tuple[str, str, int, int, bool]] = []   # (text, section, line, line_end, is_bullet)
    section = ""
    in_fence = False
    in_comment = False
    current: list | None = None              # [text, section, line, indent, line_end]

    def flush() -> None:
        nonlocal current
        if current is not None:
            items.append((current[0], current[1], current[2], current[4], True))
            current = None

    for lineno, line in enumerate(markdown.splitlines(), start=1):
        if _FENCE.match(line):
            in_fence = not in_fence
            flush()
            continue
        if in_fence:
            continue
        if "<!--" in line:
            in_comment = "-->" not in line.split("<!--", 1)[1]
            continue
        if in_comment:
            in_comment = "-->" not in line
            continue

        if not line.strip():
            flush()
            continue

        h = _HEADING.match(line)
        if h:
            flush()
            section = _clean(h.group("text"))
            continue

        b = _BULLET.match(line)
        if b:
            indent = len(b.group("indent").expandtabs(4))
            text = _clean(b.group("text"))
            if current is not None and indent > current[3]:
                current[0] = f"{current[0].rstrip('.:;')}; {text}"   # nested -> fold into parent
                current[4] = lineno
            else:
                flush()
                current = [text, section, lineno, indent, lineno]
            continue

        if current is not None and line.startswith((" ", "\t")):
            current[0] = f"{current[0]} {_clean(line)}"      # wrapped continuation line
            current[4] = lineno
            continue

        flush()
        for sentence in _SENTENCE_SPLIT.split(_clean(line)):
            if _DIRECTIVE.search(sentence) and len(sentence) > 8:
                items.append((sentence, section, lineno, lineno, False))
    flush()

    return [
        RawRule(id=f"R{i}", text=t, section=s, line=n, line_end=e, is_bullet=b)
        for i, (t, s, n, e, b) in enumerate(items, start=1)
    ]


def parse_file(path: str | Path) -> list[RawRule]:
    return parse_rules(Path(path).read_text(encoding="utf-8"))
