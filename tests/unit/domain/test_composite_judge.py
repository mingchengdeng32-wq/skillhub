"""组合裁判的单元测试：短路、阈值、异常标注"""
from app.domain.case import EvalCase, JudgeConfig, LLMJudgeConfig, NumericAssertion
from app.domain.judge import CompositeJudge, RuleJudge
from app.domain.judge_llm import LLMJudge
from app.domain.spec import ModelConfig


def _case(expected: float, threshold: float = 0.8, llm: bool = True) -> EvalCase:
    return EvalCase(
        id="c1",
        input_text="t",
        expected_output=str(expected),
        judge_config=JudgeConfig(
            assertions=[NumericAssertion(op="eq", expected=expected)],
            llm=LLMJudgeConfig(rubric="r") if llm else None,
            threshold=threshold,
        ),
    )


def test_rules_fail_llm_not_called(fake_gateway_factory):
    def boom(messages, config):
        raise AssertionError("should not call gateway")

    gw = fake_gateway_factory(boom)
    judge = CompositeJudge(RuleJudge(), LLMJudge(gw, ModelConfig(model="m")))
    r = judge.judge(_case(8), "wrong")
    assert not r.passed and r.llm_score is None
    assert gw.calls == []


def test_rules_pass_llm_called_and_threshold_applied(fake_gateway_factory):
    gw = fake_gateway_factory(lambda m, c: '{"score": 0.9, "reason": "good"}')
    judge = CompositeJudge(RuleJudge(), LLMJudge(gw, ModelConfig(model="m")))
    r = judge.judge(_case(8), "8")
    assert r.rules_passed and r.llm_score == 0.9
    assert r.passed and r.score == 0.9
    assert r.dimensions == {"correctness": True, "quality": True}


def test_below_threshold_fails(fake_gateway_factory):
    gw = fake_gateway_factory(lambda m, c: '{"score": 0.5, "reason": "poor"}')
    judge = CompositeJudge(RuleJudge(), LLMJudge(gw, ModelConfig(model="m")))
    r = judge.judge(_case(8, threshold=0.8), "8")
    assert not r.passed and r.score == 0.5
    assert r.dimensions["quality"] is False


def test_llm_error_marked_not_silent(fake_gateway_factory):
    def boom(messages, config):
        from app.domain.errors import GatewayError
        raise GatewayError("timeout")

    gw = fake_gateway_factory(boom)
    judge = CompositeJudge(RuleJudge(), LLMJudge(gw, ModelConfig(model="m")))
    r = judge.judge(_case(8), "8")
    assert not r.passed and r.error == "judge_error"
    assert "timeout" in (r.llm_reason or "")


def test_llm_error_marks_llm_dimension_failed(fake_gateway_factory):
    # LLM 裁判异常时其维度必须显式标记失败，否则全 True 维度会误导 Phase 2 归因
    def boom(messages, config):
        from app.domain.errors import GatewayError
        raise GatewayError("timeout")

    gw = fake_gateway_factory(boom)
    judge = CompositeJudge(RuleJudge(), LLMJudge(gw, ModelConfig(model="m")))
    r = judge.judge(_case(8), "8")
    assert not r.passed and r.error == "judge_error"
    assert r.dimensions["quality"] is False


def test_no_llm_config_rules_only(fake_gateway_factory):
    gw = fake_gateway_factory(lambda m, c: "unused")
    judge = CompositeJudge(RuleJudge(), LLMJudge(gw, ModelConfig(model="m")))
    r = judge.judge(_case(8, llm=False), "8")
    assert r.passed and r.llm_score is None
    assert gw.calls == []


def test_llm_judge_optional(fake_gateway_factory):
    judge = CompositeJudge(RuleJudge())
    r = judge.judge(_case(8), "8")
    assert r.passed and r.score == 1.0
