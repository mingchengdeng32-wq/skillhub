"""评测用例与裁判配置模型的单元测试"""
import pytest
from pydantic import ValidationError

from app.domain.case import (
    AssertionType,
    EvalCase,
    JsonSchemaAssertion,
    JudgeConfig,
    KeywordAssertion,
    LLMJudgeConfig,
    NumericAssertion,
    RegexAssertion,
)


def test_assertion_defaults_and_dimensions():
    num = NumericAssertion(op="eq", expected=8)
    assert num.type == AssertionType.NUMERIC
    assert num.dimension == "correctness"
    schema = JsonSchemaAssertion(schema={"type": "object"})
    assert schema.type == AssertionType.JSON_SCHEMA
    assert schema.dimension == "format"
    regex = RegexAssertion(pattern="\\d+")
    assert regex.dimension == "format"
    kw = KeywordAssertion(keywords=["违规"], mode="exclude")
    assert kw.dimension == "correctness"


def test_judge_config_parses_mixed_assertions():
    cfg = JudgeConfig(
        assertions=[
            {"type": "regex", "pattern": "\\d+", "must_match": True},
            {"type": "numeric", "path": "total", "op": "precision", "expected": 100.0, "precision": 2},
            {"type": "keyword", "keywords": ["违规"], "mode": "exclude"},
        ],
        llm=LLMJudgeConfig(rubric="评估完整性"),
        threshold=0.7,
    )
    assert len(cfg.assertions) == 3
    assert isinstance(cfg.assertions[0], RegexAssertion)
    assert isinstance(cfg.assertions[1], NumericAssertion)
    assert isinstance(cfg.assertions[2], KeywordAssertion)
    assert cfg.threshold == 0.7


def test_invalid_assertion_type_rejected():
    with pytest.raises(ValidationError):
        JudgeConfig(assertions=[{"type": "unknown_type"}])  # type: ignore[list-item]


def test_threshold_bounds():
    with pytest.raises(ValidationError):
        JudgeConfig(threshold=1.5)


def test_eval_case_defaults():
    case = EvalCase(id="c1", input_text="3加5等于几")
    assert case.context == {}
    assert case.judge_config.assertions == []
    assert case.judge_config.threshold == 0.8
