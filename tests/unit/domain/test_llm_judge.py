"""LLM 裁判的单元测试"""
import pytest

from app.domain.case import EvalCase, JudgeConfig, LLMJudgeConfig
from app.domain.errors import GatewayError, JudgeError
from app.domain.judge_llm import LLMJudge
from app.domain.spec import ModelConfig


def _case(rubric: str = "评估完整性", model: str | None = None) -> EvalCase:
    return EvalCase(
        id="c1",
        input_text="问",
        expected_output="期望",
        judge_config=JudgeConfig(llm=LLMJudgeConfig(rubric=rubric, model=model)),
    )


def test_parses_clean_json(fake_gateway_factory):
    gw = fake_gateway_factory(lambda m, c: '{"score": 0.9, "reason": "完整"}')
    judge = LLMJudge(gw, ModelConfig(model="judge-model"))
    score, reason = judge.judge(_case(), "实际")
    assert score == 0.9 and reason == "完整"


def test_parses_json_embedded_in_prose(fake_gateway_factory):
    gw = fake_gateway_factory(lambda m, c: '好的，{"score": 0.75, "reason": "还行"}，完。')
    score, _ = LLMJudge(gw, ModelConfig(model="m")).judge(_case(), "实际")
    assert score == 0.75


def test_clamps_score_out_of_range(fake_gateway_factory):
    gw = fake_gateway_factory(lambda m, c: '{"score": 1.7, "reason": "x"}')
    score, _ = LLMJudge(gw, ModelConfig(model="m")).judge(_case(), "实际")
    assert score == 1.0


def test_unparseable_output_raises(fake_gateway_factory):
    gw = fake_gateway_factory(lambda m, c: "score: zero, reason: none")
    with pytest.raises(JudgeError, match="unparseable"):
        LLMJudge(gw, ModelConfig(model="m")).judge(_case(), "实际")


def test_non_finite_score_raises(fake_gateway_factory):
    # json.loads 接受 NaN 字面量；非有限分值必须显式拒绝，避免污染下游聚合
    gw = fake_gateway_factory(lambda m, c: '{"score": NaN, "reason": "x"}')
    with pytest.raises(JudgeError, match="non-finite"):
        LLMJudge(gw, ModelConfig(model="m")).judge(_case(), "实际")


def test_missing_score_field_raises(fake_gateway_factory):
    gw = fake_gateway_factory(lambda m, c: '{"reason": "只有理由"}')
    with pytest.raises(JudgeError, match="missing fields"):
        LLMJudge(gw, ModelConfig(model="m")).judge(_case(), "实际")


def test_gateway_error_wrapped_as_judge_error(fake_gateway_factory):
    def boom(messages, config):
        raise GatewayError("timeout")

    gw = fake_gateway_factory(boom)
    with pytest.raises(JudgeError, match="gateway error"):
        LLMJudge(gw, ModelConfig(model="m")).judge(_case(), "实际")


def test_model_override_from_case_config(fake_gateway_factory):
    seen = {}

    def responder(messages, config):
        seen["model"] = config.model
        return '{"score": 0.5, "reason": ""}'

    gw = fake_gateway_factory(responder)
    LLMJudge(gw, ModelConfig(model="default-judge")).judge(_case(model="cheap-judge"), "实际")
    assert seen["model"] == "cheap-judge"
