"""SkillSpec：skill 的规范化模型，屏蔽 workbuddy 导出格式差异"""
import re
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, model_validator

from app.domain.errors import SkillSpecError

_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


def extract_placeholders(template: str) -> set[str]:
    """提取 prompt 模板中的 {变量名} 占位符"""
    return set(_PLACEHOLDER_RE.findall(template))


def fill_template(template: str, values: dict[str, Any]) -> str:
    """用值填充模板占位符，未知占位符原样保留"""
    return _PLACEHOLDER_RE.sub(lambda m: str(values.get(m.group(1), m.group(0))), template)


class VariableType(StrEnum):
    STRING = "string"
    NUMBER = "number"
    BOOLEAN = "boolean"


class VariableDef(BaseModel):
    """prompt 槽位定义"""

    name: str = Field(min_length=1)
    vtype: VariableType = VariableType.STRING
    required: bool = True
    default: Any = None
    description: str = ""


class ModelConfig(BaseModel):
    """模型调用配置（执行与裁判共用）"""

    model: str
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    max_tokens: int = Field(default=2048, ge=1)
    seed: int | None = None


class SkillType(StrEnum):
    PROMPT = "prompt"
    WORKFLOW = "workflow"


class SkillSpec(BaseModel):
    """skill 规范化模型：导入层任何格式最终都映射为它"""

    name: str = Field(min_length=1)
    skill_type: SkillType
    prompt_template: str | None = None
    workflow_def: dict[str, Any] | None = None
    variables: list[VariableDef] = Field(default_factory=list)
    model_defaults: ModelConfig

    @model_validator(mode="after")
    def _validate(self) -> "SkillSpec":
        names = [v.name for v in self.variables]
        if len(names) != len(set(names)):
            raise SkillSpecError(f"duplicate variable names: {names}")
        if self.skill_type == SkillType.PROMPT:
            if not self.prompt_template:
                raise SkillSpecError("prompt_template required for prompt skill")
            undefined = extract_placeholders(self.prompt_template) - set(names)
            if undefined:
                raise SkillSpecError(
                    f"template placeholders not defined as variables: {sorted(undefined)}"
                )
        if self.skill_type == SkillType.WORKFLOW and not self.workflow_def:
            raise SkillSpecError("workflow_def required for workflow skill")
        return self
