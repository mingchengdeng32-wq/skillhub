"""执行器的单元测试：变量填充、缺参、网关异常、对照组"""
from app.domain.errors import GatewayError
from app.domain.runner import ControlRunner, LocalReplayRunner
from app.domain.spec import (
    ModelConfig,
    SkillSpec,
    SkillType,
    VariableDef,
    VariableType,
)
from app.domain.case import EvalCase


def _spec() -> SkillSpec:
    return SkillSpec(
        name="s",
        skill_type=SkillType.PROMPT,
        prompt_template="算{a}加{b}={c}",
        variables=[
            VariableDef(name="a", vtype=VariableType.NUMBER, required=True),
            VariableDef(name="b", vtype=VariableType.NUMBER, required=True),
            VariableDef(name="c", required=False, default="?"),
        ],
        model_defaults=ModelConfig(model="m"),
    )


def _case(context: dict) -> EvalCase:
    return EvalCase(id="c1", input_text="1加2", context=context)


def test_local_replay_fills_variables_and_defaults(fake_gateway_factory):
    seen = {}

    def responder(messages, config):
        seen["prompt"] = messages[-1]["content"]
        return "3"

    gw = fake_gateway_factory(responder)
    execution = LocalReplayRunner(gw).execute(_spec(), _case({"a": 1, "b": 2}), ModelConfig(model="m"))
    assert execution.error is None
    assert seen["prompt"] == "算1加2=?"
    assert execution.actual_output == "3"


def test_missing_required_variable_records_error(fake_gateway_factory):
    gw = fake_gateway_factory(lambda m, c: "x")
    execution = LocalReplayRunner(gw).execute(_spec(), _case({"a": 1}), ModelConfig(model="m"))
    assert execution.error == "missing_variable:b"
    assert execution.actual_output == ""
    assert gw.calls == []


def test_none_spec_rejected(fake_gateway_factory):
    gw = fake_gateway_factory(lambda m, c: "x")
    execution = LocalReplayRunner(gw).execute(None, _case({"a": 1, "b": 2}), ModelConfig(model="m"))
    assert execution.error == "spec_required"


def test_gateway_error_recorded(fake_gateway_factory):
    def boom(messages, config):
        raise GatewayError("503")

    gw = fake_gateway_factory(boom)
    execution = LocalReplayRunner(gw).execute(_spec(), _case({"a": 1, "b": 2}), ModelConfig(model="m"))
    assert execution.error and execution.error.startswith("gateway_error")


def test_workflow_spec_rejected_by_local_replay(fake_gateway_factory):
    """WORKFLOW 类型 skill 在 Phase 1 不允许平台内重放，必须显式报错且不触网关"""
    spec = SkillSpec(
        name="w",
        skill_type=SkillType.WORKFLOW,
        workflow_def={"steps": []},
        model_defaults=ModelConfig(model="m"),
    )
    gw = fake_gateway_factory(lambda m, c: "x")
    execution = LocalReplayRunner(gw).execute(spec, _case({}), ModelConfig(model="m"))
    assert execution.error and execution.error.startswith("unsupported_skill_type:")
    assert gw.calls == []


def test_control_runner_asks_bare_question(fake_gateway_factory):
    seen = {}

    def responder(messages, config):
        seen["prompt"] = messages[-1]["content"]
        return "不知道"

    gw = fake_gateway_factory(responder)
    case = _case({"a": 1})
    execution = ControlRunner(gw).execute(None, case, ModelConfig(model="m"))
    assert execution.error is None
    assert seen["prompt"] == "1加2"  # 用例原始输入，忽略 spec 与 context
