"""评测用例（EvalCase）与裁判配置（JudgeConfig）模型

裁判配置挂在用例上：同一 skill 的不同用例可考不同维度。
断言使用 discriminated union，按 type 字段反序列化。
"""
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field


class AssertionType(StrEnum):
    JSON_SCHEMA = "json_schema"
    REGEX = "regex"
    NUMERIC = "numeric"
    KEYWORD = "keyword"


class Assertion(BaseModel):
    """断言基类：dimension 用于评分聚合归因"""

    dimension: str = "correctness"


class JsonSchemaAssertion(Assertion):
    type: Literal[AssertionType.JSON_SCHEMA] = AssertionType.JSON_SCHEMA
    schema: dict[str, Any]
    dimension: str = "format"


class RegexAssertion(Assertion):
    type: Literal[AssertionType.REGEX] = AssertionType.REGEX
    pattern: str
    must_match: bool = True
    dimension: str = "format"


class NumericAssertion(Assertion):
    type: Literal[AssertionType.NUMERIC] = AssertionType.NUMERIC
    path: str = ""
    op: Literal["eq", "range", "precision"]
    expected: float | None = None
    min_value: float | None = None
    max_value: float | None = None
    precision: int | None = None


class KeywordAssertion(Assertion):
    type: Literal[AssertionType.KEYWORD] = AssertionType.KEYWORD
    keywords: list[str] = Field(default_factory=list)
    mode: Literal["include", "exclude"] = "include"


Assertion = Annotated[
    JsonSchemaAssertion | RegexAssertion | NumericAssertion | KeywordAssertion,
    Field(discriminator="type"),
]


class LLMJudgeConfig(BaseModel):
    """LLM 裁判配置：rubric 打分，维度默认 quality"""

    rubric: str
    model: str | None = None
    dimension: str = "quality"


class JudgeConfig(BaseModel):
    """单条用例的裁判配置"""

    assertions: list[Assertion] = Field(default_factory=list)
    llm: LLMJudgeConfig | None = None
    threshold: float = Field(default=0.8, ge=0.0, le=1.0)


class EvalCase(BaseModel):
    """golden dataset 中的单条评测用例"""

    id: str
    input_text: str
    context: dict[str, Any] = Field(default_factory=dict)
    expected_output: str = ""
    judge_config: JudgeConfig = Field(default_factory=JudgeConfig)
