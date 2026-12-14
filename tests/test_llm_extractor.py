"""LLM extractor tests with a fake client: no network, no API key."""

from types import SimpleNamespace

import pytest

from rulec.extract.llm import ExtractedRule, ExtractionResult, LLMError, LLMExtractor
from rulec.ir import RuleKind
from rulec.parser import RawRule

RAW = [
    RawRule("R1", "Never edit db/migrations"),
    RawRule("R2", "Keep code clean"),
    RawRule("R3", "Use pnpm, never npm"),
]


def x(id, kind, **kw):
    base = dict(id=id, kind=kind, tools=[], path_globs=[], command_patterns=[], content_patterns=[],
                existing_files_only=False,
                requires_command_pattern=None, requires_success=True, gate_stage=None, message="", reasoning="r")
    base.update(kw)
    return ExtractedRule(**base)


class FakeClient:
    def __init__(self, result=None, stop_reason="end_turn"):
        self.calls = []
        self.result = result
        self.stop_reason = stop_reason
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=self._parse))

    def _parse(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(stop_reason=self.stop_reason, parsed_output=self.result,
                               usage=SimpleNamespace(input_tokens=1200, output_tokens=300))


def test_converts_model_output_to_ir():
    client = FakeClient(ExtractionResult(rules=[
        x("R1", "block", tools=["Edit", "Bash"], path_globs=["db/migrations/**"], message="Create a new migration."),
        x("R2", "advisory"),
        x("R3", "block", tools=["Bash"], command_patterns=[r"(^|\s)npm(\s|$)"], message="Use pnpm."),
    ]))
    rules = LLMExtractor(client=client).extract(RAW)
    assert [r.kind for r in rules] == [RuleKind.BLOCK, RuleKind.ADVISORY, RuleKind.BLOCK]
    assert all(r.origin == "llm" for r in rules)
    assert rules[0].source == "Never edit db/migrations"


def test_request_shape():
    client = FakeClient(ExtractionResult(rules=[x("R1", "advisory"), x("R2", "advisory"), x("R3", "advisory")]))
    ex = LLMExtractor(client=client)
    ex.extract(RAW)
    call = client.calls[0]
    assert call["model"] == "claude-opus-5-5"
    assert call["output_format"] is ExtractionResult
    assert call["fallbacks"] == "default"
    assert "R3" in call["messages"][0]["content"]
    assert ex.usage == {"input_tokens": 1200, "output_tokens": 300}


def test_invalid_regex_falls_back_to_heuristic():
    client = FakeClient(ExtractionResult(rules=[
        x("R1", "block", tools=["Bash"], command_patterns=["(unclosed"], message="m"),
        x("R2", "advisory"), x("R3", "advisory"),
    ]))
    rules = LLMExtractor(client=client).extract(RAW)
    assert rules[0].origin == "heuristic"
    assert rules[0].notes.startswith("REVIEW")
    assert rules[0].kind == RuleKind.BLOCK          # heuristic still got it right


def test_missing_rule_falls_back():
    client = FakeClient(ExtractionResult(rules=[x("R1", "advisory")]))
    rules = LLMExtractor(client=client).extract(RAW)
    assert rules[2].origin == "heuristic" and rules[2].kind == RuleKind.BLOCK


def test_block_without_message_is_rejected_and_falls_back():
    client = FakeClient(ExtractionResult(rules=[
        x("R1", "block", tools=["Edit"], path_globs=["db/**"], message=""),
        x("R2", "advisory"), x("R3", "advisory"),
    ]))
    assert LLMExtractor(client=client).extract(RAW)[0].origin == "heuristic"


def test_refusal_raises():
    with pytest.raises(LLMError, match="declined"):
        LLMExtractor(client=FakeClient(None, stop_reason="refusal")).extract(RAW)


def test_schema_is_accepted_by_sdk():
    """The SDK must be able to turn our Pydantic model into a structured-output schema."""
    from anthropic.lib._parse._transform import to_json_output_format

    fmt = to_json_output_format(ExtractionResult)
    assert fmt["type"] == "json_schema"
    assert "rules" in fmt["schema"]["properties"]
