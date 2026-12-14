"""Extractors: turn raw rule text into IR rules.

Two implementations share one interface:
  * HeuristicExtractor - offline, deterministic pattern library (no API key)
  * LLMExtractor       - Claude with schema-validated structured output
"""

from __future__ import annotations

from typing import Protocol

from rulec.ir import Rule
from rulec.parser import RawRule


class Extractor(Protocol):
    name: str

    def extract(self, rules: list[RawRule]) -> list[Rule]: ...


from rulec.extract.heuristic import HeuristicExtractor  # noqa: E402
from rulec.extract.llm import LLMError, LLMExtractor  # noqa: E402

__all__ = ["Extractor", "HeuristicExtractor", "LLMExtractor", "LLMError"]
