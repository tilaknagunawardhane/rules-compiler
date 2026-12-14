"""Compiler pipeline: rules file -> raw rules -> IR policy (-> hooks)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from rulec.extract import HeuristicExtractor, LLMError, LLMExtractor
from rulec.ir import Policy, Rule
from rulec.parser import RawRule, parse_file

ExtractorName = Literal["auto", "llm", "heuristic"]


@dataclass
class CompileResult:
    policy: Policy
    raw_rules: list[RawRule]
    extractor: str
    warnings: list[str] = field(default_factory=list)
    usage: dict[str, int] = field(default_factory=dict)

    @property
    def enforced(self) -> list[Rule]:
        return [r for r in self.policy.rules if r.enforceable]


def compile_rules(
    rules_file: str | Path,
    extractor: ExtractorName = "auto",
    mode: Literal["enforce", "monitor"] = "enforce",
    model: str | None = None,
    llm_client=None,
) -> CompileResult:
    raw = parse_file(rules_file)
    warnings: list[str] = []
    used = extractor

    if extractor in ("auto", "llm"):
        llm = LLMExtractor(model=model, client=llm_client) if model else LLMExtractor(client=llm_client)
        try:
            rules = llm.extract(raw)
            used = "llm"
            usage = llm.usage
        except Exception as exc:  # noqa: BLE001 - any LLM failure -> offline fallback in auto mode
            if extractor == "llm":
                raise LLMError(f"LLM extraction failed: {exc}") from exc
            warnings.append(f"LLM unavailable ({type(exc).__name__}: {str(exc)[:120]}); used offline heuristic extractor")
            rules, used, usage = HeuristicExtractor().extract(raw), "heuristic", {}
    else:
        rules, usage = HeuristicExtractor().extract(raw), {}

    policy = Policy(mode=mode, rules=rules)
    return CompileResult(policy=policy, raw_rules=raw, extractor=used, warnings=warnings, usage=usage)


def load_or_compile(
    rules_file: str | Path, policy_path: str | Path | None = None
) -> tuple[list[RawRule], Policy, list[str]]:
    """Use the compiled policy next to the rules file if it still matches; else compile offline.

    The policy matches when every rule id points at the same source text, i.e.
    the rules file hasn't changed since `rulec compile`.
    """
    rules_file = Path(rules_file)
    raw = parse_file(rules_file)
    path = Path(policy_path) if policy_path else rules_file.resolve().parent / ".rulec" / "policy.yaml"
    notes: list[str] = []
    if path.exists():
        policy = Policy.load(path)
        sources = {r.id: r.source for r in policy.rules}
        if all(sources.get(r.id) == r.text for r in raw) and len(sources) == len(raw):
            return raw, policy, [f"using compiled policy {path}"]
        notes.append(f"{path} is out of date with {rules_file.name}; re-run `rulec compile`. Using the offline extractor for now.")
    else:
        notes.append("no compiled policy found; using the offline extractor (run `rulec compile` for LLM extraction)")
    return raw, Policy(rules=HeuristicExtractor().extract(raw)), notes
