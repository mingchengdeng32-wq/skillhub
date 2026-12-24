"""引擎自证：已知答案的 skill + 用例，引擎分数必须与手算值一致

手算答案：
  c1 (3+5=8)：skill 组通过（score 1.0）；对照组裸模型答不出（0.0）
  c2 (1+2，期望故意写错 4)：skill 组挂（score 0.0）；对照组也挂（0.0）
  → skill 总分 0.5，通过率 0.5，对照 0.0，delta +0.5
"""
from app.domain.case import EvalCase, JudgeConfig, NumericAssertion
from app.domain.compare import compare_baseline, compare_control
from app.domain.judge import CompositeJudge, RuleJudge
from app.domain.runner import ControlRunner, LocalReplayRunner
from app.domain.scorer import aggregate
from app.domain.spec import ModelConfig, SkillSpec, SkillType, VariableDef, VariableType


def _spec() -> SkillSpec:
    return SkillSpec(
        name="adder",
        skill_type=SkillType.PROMPT,
        prompt_template="计算{a}加{b}，只输出数字",
        variables=[
            VariableDef(name="a", vtype=VariableType.NUMBER, required=True),
            VariableDef(name="b", vtype=VariableType.NUMBER, required=True),
        ],
        model_defaults=ModelConfig(model="fake"),
    )


def _responder(messages, config):
    """确定性伪模型：带"计算"前缀的是 skill 重放，否则是裸模型对照"""
    text = messages[-1]["content"]
    if "计算" in text:
        return "8" if ("3" in text and "5" in text) else "3"
    return "无法回答"


def _case(case_id: str, a: int, b: int, expected: float) -> EvalCase:
    return EvalCase(
        id=case_id,
        input_text=f"{a}加{b}等于几",
        context={"a": a, "b": b},
        expected_output=str(expected),
        judge_config=JudgeConfig(assertions=[NumericAssertion(op="eq", expected=expected)]),
    )


def test_reproduction_consistency(fake_gateway_factory):
    """复现一致性：同输入重放必须逐字段一致，支撑一键复跑"""
    spec = _spec()
    case = _case("c1", 3, 5, 8)

    executions = []
    judge_results = []
    for _ in range(2):
        gateway = fake_gateway_factory(_responder)  # 每次全新伪网关实例
        execution = LocalReplayRunner(gateway).execute(spec, case, ModelConfig(model="fake"))
        assert execution.error is None
        executions.append(execution)
        judge_results.append(CompositeJudge(RuleJudge()).judge(case, execution.actual_output))

    assert executions[0].model_dump() == executions[1].model_dump()
    assert judge_results[0].model_dump() == judge_results[1].model_dump()

    reports = [aggregate("run-1", list(judge_results)) for _ in range(2)]
    assert reports[0].model_dump() == reports[1].model_dump()


def test_known_answer_end_to_end(fake_gateway_factory):
    gateway = fake_gateway_factory(_responder)
    runner = LocalReplayRunner(gateway)
    judge = CompositeJudge(RuleJudge())  # 无 LLM：纯规则链路手算可验证

    cases = [_case("c1", 3, 5, 8), _case("c2", 1, 2, 4)]
    results = []
    for case in cases:
        execution = runner.execute(_spec(), case, ModelConfig(model="fake"))
        assert execution.error is None
        results.append(judge.judge(case, execution.actual_output))

    report = aggregate("run-1", results)
    assert report.total_cases == 2
    assert report.passed_cases == 1
    assert report.total_score == 0.5
    assert report.pass_rate == 0.5
    assert [(d.name, d.score) for d in report.dimension_scores] == [("correctness", 0.5)]

    control_runner = ControlRunner(gateway)
    control_results = []
    for case in cases:
        execution = control_runner.execute(None, case, ModelConfig(model="fake"))
        assert execution.error is None
        control_results.append(judge.judge(case, execution.actual_output))

    ab = compare_control(results, control_results)
    assert ab.skill_total == 0.5
    assert ab.control_total == 0.0
    assert ab.delta_total == 0.5
    assert ab.delta_pass_rate == 0.5

    regression = compare_baseline(results, results)
    assert regression.ok
    assert regression.regression_count == 0
