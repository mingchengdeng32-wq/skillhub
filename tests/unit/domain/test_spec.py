"""SkillSpec 规范化模型的单元测试"""
import pytest
from pydantic import ValidationError

from app.domain.errors import SkillSpecError
from app.domain.spec import (
    ModelConfig,
    SkillSpec,
    SkillType,
    VariableDef,
    VariableType,
    extract_placeholders,
    fill_template,
)


def _number_var(name: str) -> VariableDef:
    return VariableDef(name=name, vtype=VariableType.NUMBER, required=True)


def test_valid_prompt_spec():
    spec = SkillSpec(
        name="adder",
        skill_type=SkillType.PROMPT,
        prompt_template="计算{a}加{b}，只输出数字",
        variables=[_number_var("a"), _number_var("b")],
        model_defaults=ModelConfig(model="qwen-max"),
    )
    assert spec.model_defaults.temperature == 0.0


def test_prompt_requires_template():
    with pytest.raises(SkillSpecError, match="prompt_template required"):
        SkillSpec(name="x", skill_type=SkillType.PROMPT, model_defaults=ModelConfig(model="m"))


def test_workflow_requires_def():
    with pytest.raises(SkillSpecError, match="workflow_def required"):
        SkillSpec(name="x", skill_type=SkillType.WORKFLOW, model_defaults=ModelConfig(model="m"))


def test_duplicate_variable_names_rejected():
    with pytest.raises(SkillSpecError, match="duplicate variable names"):
        SkillSpec(
            name="x",
            skill_type=SkillType.PROMPT,
            prompt_template="{a}",
            variables=[_number_var("a"), _number_var("a")],
            model_defaults=ModelConfig(model="m"),
        )


def test_template_placeholder_must_be_defined():
    with pytest.raises(SkillSpecError, match="not defined as variables"):
        SkillSpec(
            name="x",
            skill_type=SkillType.PROMPT,
            prompt_template="{a}和{ghost}",
            variables=[_number_var("a")],
            model_defaults=ModelConfig(model="m"),
        )


def test_model_config_bounds_enforced():
    with pytest.raises(ValidationError):
        ModelConfig(model="m", temperature=3.0)


def test_extract_placeholders():
    assert extract_placeholders("算{a}加{b}，输出{result}") == {"a", "b", "result"}
    assert extract_placeholders("无占位符") == set()


def test_fill_template_replaces_known_keeps_unknown():
    assert fill_template("算{a}加{b}", {"a": 3, "b": 5}) == "算3加5"
    assert fill_template("{known}-{ghost}", {"known": "K"}) == "K-{ghost}"
