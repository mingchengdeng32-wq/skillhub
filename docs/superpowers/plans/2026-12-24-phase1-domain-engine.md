# Phase 1: 评测引擎内核（Domain Engine）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 实现 Skill 评测平台的 domain 引擎内核——SkillSpec 规范化模型、workbuddy 文件导入适配器、混合裁判器（规则+LLM）、双轨执行器、评分聚合、A/B 对照与回归对比——全部为纯 Python，零框架依赖，完整单测覆盖。

**Architecture:** 模块化单体的 domain 层（对应设计文档第 4 节）。所有引擎组件以 Protocol 定义接口（Runner/Judge/ModelGateway/SkillImporter），实现与调用方解耦，测试用 Fake 替代。模型用 Pydantic v2，异常按子域细分。

**Tech Stack:** Python 3.11+ / Pydantic v2 / PyYAML / jsonschema / pytest

**Spec:** `docs/superpowers/specs/2026-12-24-skill-eval-platform-design.md`（Phase 1 覆盖其第 4、5、6、7 节的 domain 层部分）

## Global Constraints

- Python 3.11+，全部代码使用 type hints
- 代码注释使用中文，标识符使用英文
- 禁止 `print` 调试，使用 `logging` 模块
- 禁止裸 `except` 和 `except Exception`，必须捕获具体异常
- Pydantic v2 语法（`model_validator`/`Field(discriminator=...)`，非 v1 的 `@validator`）
- 测试使用 pytest，每个任务先写失败测试再实现（TDD）
- Git commit message 使用英文、简洁明确
- 不安装本计划未声明的第三方依赖
- 本计划不含：数据库/持久化、Web 层、异步执行编排、EDD 调优 loop、网关重试（属 Phase 2-4）

## 里程碑路线图

| Phase | 内容 | 交付物 |
|-------|------|--------|
| **1（本计划）** | domain 引擎内核 | 可完整单测的纯 Python 评测引擎 |
| 2 | 持久化 + service 编排 | SQLite 落库、Run 状态机、断点恢复、网关重试 |
| 3 | Web 层（FastAPI+HTMX） | 导入向导、用例管理、评测控制台、报告页、workflow 清单导出/结果回传 |
| 4 | EDD 调优 loop | 归因聚类、调优建议、草稿确认、自动重跑 |

---

### Task 1: 项目骨架与领域异常体系

**Files:**
- Create: `requirements.txt`
- Create: `pyproject.toml`
- Create: `.gitignore`
- Create: `app/__init__.py`
- Create: `app/domain/__init__.py`
- Create: `app/domain/errors.py`
- Create: `tests/__init__.py`、`tests/unit/__init__.py`、`tests/unit/domain/__init__.py`（空包标记）
- Test: `tests/unit/domain/test_errors.py`

**Interfaces:**
- Consumes: 无（第一个任务）
- Produces:
  - `FieldError` — frozen dataclass，字段 `(field: str, message: str, raw_value: str = "")`
  - `DomainError(Exception)` — 领域异常基类
  - `SkillImportError(DomainError)` — 属性 `field_errors: list[FieldError]`
  - `SkillSpecError` / `GatewayError` / `JudgeError` / `ManifestError` / `ScorerError`（均继承 DomainError）

- [ ] **Step 1: 创建项目骨架文件**

`requirements.txt`:
```text
pydantic>=2.6
PyYAML>=6.0
jsonschema>=4.21
pytest>=8.0
```

`pyproject.toml`:
```toml
[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "-q"
pythonpath = ["."]
```

`.gitignore`:
```text
.venv/
__pycache__/
*.pyc
.pytest_cache/
```

首次建虚拟环境并装依赖（仅执行一次）：
```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

- [ ] **Step 2: 写失败测试**

`tests/unit/domain/test_errors.py`:
```python
"""领域异常体系的单元测试"""
import pytest

from app.domain.errors import (
    DomainError,
    FieldError,
    GatewayError,
    JudgeError,
    ManifestError,
    ScorerError,
    SkillImportError,
    SkillSpecError,
)


def test_field_error_is_frozen():
    err = FieldError(field="name", message="missing", raw_value="None")
    with pytest.raises(AttributeError):
        err.field = "other"  # type: ignore[misc]


def test_import_error_carries_field_errors():
    fe = FieldError(field="name", message="missing required field")
    err = SkillImportError([fe])
    assert len(err.field_errors) == 1
    assert err.field_errors[0].field == "name"
    assert "1 field error" in str(err)


def test_all_errors_inherit_domain_error():
    for cls in (SkillSpecError, SkillImportError, GatewayError, JudgeError, ManifestError, ScorerError):
        assert issubclass(cls, DomainError)
```

- [ ] **Step 3: 运行测试确认失败**

Run: `.venv\Scripts\python -m pytest tests/unit/domain/test_errors.py -v`
Expected: FAIL（`ModuleNotFoundError: No module named 'app.domain.errors'`）

- [ ] **Step 4: 实现**

`app/domain/errors.py`:
```python
"""领域层异常体系：按子域细分，由上层统一映射"""
from dataclasses import dataclass


@dataclass(frozen=True)
class FieldError:
    """导入解析时的字段级错误明细"""

    field: str
    message: str
    raw_value: str = ""


class DomainError(Exception):
    """领域异常基类"""


class SkillSpecError(DomainError):
    """SkillSpec 校验失败"""


class SkillImportError(DomainError):
    """skill 文件导入失败，携带字段级错误明细"""

    def __init__(self, field_errors: list[FieldError]) -> None:
        self.field_errors = field_errors
        super().__init__(f"skill import failed: {len(field_errors)} field error(s)")


class GatewayError(DomainError):
    """模型网关调用失败"""


class JudgeError(DomainError):
    """裁判执行失败"""


class ManifestError(DomainError):
    """workflow 清单/结果文件校验失败"""


class ScorerError(DomainError):
    """聚合评分失败"""
```

- [ ] **Step 5: 运行测试确认通过**

Run: `.venv\Scripts\python -m pytest tests/unit/domain/test_errors.py -v`
Expected: PASS（3 passed）

- [ ] **Step 6: Commit**

```powershell
git add .
git commit -m "chore: scaffold project and domain error hierarchy"
```

---

### Task 2: SkillSpec 规范化模型

**Files:**
- Create: `app/domain/spec.py`
- Test: `tests/unit/domain/test_spec.py`

**Interfaces:**
- Consumes: `SkillSpecError`（Task 1）
- Produces:
  - `VariableType(StrEnum)`：`STRING="string"` / `NUMBER="number"` / `BOOLEAN="boolean"`
  - `VariableDef(BaseModel)`：`name: str`、`vtype: VariableType = VariableType.STRING`、`required: bool = True`、`default: Any = None`、`description: str = ""`
  - `ModelConfig(BaseModel)`：`model: str`、`temperature: float = Field(default=0.0, ge=0.0, le=2.0)`、`max_tokens: int = Field(default=2048, ge=1)`、`seed: int | None = None`
  - `SkillType(StrEnum)`：`PROMPT="prompt"` / `WORKFLOW="workflow"`
  - `SkillSpec(BaseModel)`：`name`、`skill_type`、`prompt_template: str | None`、`workflow_def: dict[str, Any] | None`、`variables: list[VariableDef]`、`model_defaults: ModelConfig`
  - `extract_placeholders(template: str) -> set[str]`
  - `fill_template(template: str, values: dict[str, Any]) -> str`（未知占位符原样保留）

- [ ] **Step 1: 写失败测试**

`tests/unit/domain/test_spec.py`:
```python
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
```

- [ ] **Step 2: 运行测试确认失败**

Run: `.venv\Scripts\python -m pytest tests/unit/domain/test_spec.py -v`
Expected: FAIL（`ModuleNotFoundError: No module named 'app.domain.spec'`）

- [ ] **Step 3: 实现**

`app/domain/spec.py`:
```python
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
```

- [ ] **Step 4: 运行测试确认通过**

Run: `.venv\Scripts\python -m pytest tests/unit/domain/test_spec.py -v`
Expected: PASS（8 passed）

- [ ] **Step 5: Commit**

```powershell
git add app/domain/spec.py tests/unit/domain/test_spec.py
git commit -m "feat(domain): add SkillSpec canonical model"
```

---

### Task 3: 评测用例与裁判配置模型

**Files:**
- Create: `app/domain/case.py`
- Test: `tests/unit/domain/test_case.py`

**Interfaces:**
- Consumes: 无
- Produces:
  - `AssertionType(StrEnum)`：`JSON_SCHEMA="json_schema"` / `REGEX="regex"` / `NUMERIC="numeric"` / `KEYWORD="keyword"`
  - `Assertion(BaseModel)`：基类，字段 `dimension: str = "correctness"`（子类覆盖默认值）
  - `JsonSchemaAssertion(Assertion)`：`type: Literal[AssertionType.JSON_SCHEMA]`、`schema: dict[str, Any]`、`dimension: str = "format"`
  - `RegexAssertion(Assertion)`：`type: Literal[AssertionType.REGEX]`、`pattern: str`、`must_match: bool = True`、`dimension: str = "format"`
  - `NumericAssertion(Assertion)`：`type: Literal[AssertionType.NUMERIC]`、`path: str = ""`、`op: Literal["eq","range","precision"]`、`expected: float | None = None`、`min_value: float | None = None`、`max_value: float | None = None`、`precision: int | None = None`
  - `KeywordAssertion(Assertion)`：`type: Literal[AssertionType.KEYWORD]`、`keywords: list[str]`、`mode: Literal["include","exclude"] = "include"`
  - `Assertion`（模块级联合类型）= `Annotated[JsonSchemaAssertion | RegexAssertion | NumericAssertion | KeywordAssertion, Field(discriminator="type")]`
  - `LLMJudgeConfig(BaseModel)`：`rubric: str`、`model: str | None = None`、`dimension: str = "quality"`
  - `JudgeConfig(BaseModel)`：`assertions: list[Assertion] = Field(default_factory=list)`、`llm: LLMJudgeConfig | None = None`、`threshold: float = Field(default=0.8, ge=0.0, le=1.0)`
  - `EvalCase(BaseModel)`：`id: str`、`input_text: str`、`context: dict[str, Any] = Field(default_factory=dict)`、`expected_output: str = ""`、`judge_config: JudgeConfig = Field(default_factory=JudgeConfig)`

- [ ] **Step 1: 写失败测试**

`tests/unit/domain/test_case.py`:
```python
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
```

- [ ] **Step 2: 运行测试确认失败**

Run: `.venv\Scripts\python -m pytest tests/unit/domain/test_case.py -v`
Expected: FAIL（`ModuleNotFoundError: No module named 'app.domain.case'`）

- [ ] **Step 3: 实现**

`app/domain/case.py`:
```python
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
```

- [ ] **Step 4: 运行测试确认通过**

Run: `.venv\Scripts\python -m pytest tests/unit/domain/test_case.py -v`
Expected: PASS（5 passed）

- [ ] **Step 5: Commit**

```powershell
git add app/domain/case.py tests/unit/domain/test_case.py
git commit -m "feat(domain): add eval case and judge config models"
```

---

### Task 4: 模型网关协议与测试伪网关

**Files:**
- Create: `app/domain/gateway.py`
- Create: `tests/conftest.py`
- Test: `tests/unit/domain/test_gateway.py`

**Interfaces:**
- Consumes: `ModelConfig`（Task 2）
- Produces:
  - `GatewayResponse(BaseModel)`：`text: str`、`prompt_tokens: int = 0`、`completion_tokens: int = 0`、`latency_ms: int = 0`
  - `ModelGateway(Protocol)`：`complete(messages: list[dict[str, str]], config: ModelConfig) -> GatewayResponse`
  - pytest fixture `fake_gateway_factory` — 构造 `FakeGateway(responder)`，`responder(messages, config) -> str`，实例记录 `.calls: list[list[dict[str, str]]]`

- [ ] **Step 1: 写失败测试**

`tests/unit/domain/test_gateway.py`:
```python
"""模型网关协议与伪网关的单元测试"""
from app.domain.gateway import GatewayResponse
from app.domain.spec import ModelConfig


def test_fake_gateway_records_calls(fake_gateway_factory):
    gw = fake_gateway_factory(lambda messages, config: "ok")
    resp = gw.complete([{"role": "user", "content": "hi"}], ModelConfig(model="m"))
    assert isinstance(resp, GatewayResponse)
    assert resp.text == "ok"
    assert len(gw.calls) == 1
```

- [ ] **Step 2: 运行测试确认失败**

Run: `.venv\Scripts\python -m pytest tests/unit/domain/test_gateway.py -v`
Expected: FAIL（fixture `fake_gateway_factory` 不存在 / `No module named 'app.domain.gateway'`）

- [ ] **Step 3: 实现**

`app/domain/gateway.py`:
```python
"""模型网关抽象：domain 层不依赖具体 HTTP 客户端，实现由上层注入"""
from typing import Protocol

from pydantic import BaseModel

from app.domain.spec import ModelConfig


class GatewayResponse(BaseModel):
    text: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0


class ModelGateway(Protocol):
    """OpenAI 兼容 chat completion 的最小抽象"""

    def complete(self, messages: list[dict[str, str]], config: ModelConfig) -> GatewayResponse:
        ...
```

`tests/conftest.py`:
```python
"""测试共享夹具"""
import pytest

from app.domain.gateway import GatewayResponse


class FakeGateway:
    """按 responder 回调生成响应的伪网关，并记录调用"""

    def __init__(self, responder) -> None:
        self._responder = responder
        self.calls: list[list[dict[str, str]]] = []

    def complete(self, messages, config):
        self.calls.append(messages)
        text = self._responder(messages, config)
        return GatewayResponse(text=text, prompt_tokens=1, completion_tokens=1, latency_ms=1)


@pytest.fixture
def fake_gateway_factory():
    return FakeGateway
```

- [ ] **Step 4: 运行测试确认通过**

Run: `.venv\Scripts\python -m pytest tests/unit/domain/test_gateway.py -v`
Expected: PASS（1 passed）

- [ ] **Step 5: Commit**

```powershell
git add app/domain/gateway.py tests/conftest.py tests/unit/domain/test_gateway.py
git commit -m "feat(domain): add model gateway protocol and fake gateway"
```

---

### Task 5: WorkbuddyImporter 导入适配器

**Files:**
- Create: `app/domain/importers.py`
- Test: `tests/unit/domain/test_importers.py`

**Interfaces:**
- Consumes: `SkillSpec`/`SkillType`/`VariableDef`/`VariableType`/`ModelConfig`（Task 2）、`FieldError`/`SkillImportError`/`SkillSpecError`（Task 1）
- Produces:
  - `SkillImporter(Protocol)`：`parse(raw: bytes) -> SkillSpec`
  - `WorkbuddyImporter` — 首个实现，映射失败抛 `SkillImportError`（携带字段级明细）

假设的导出结构（v1，拿到真实样本后修订映射，见设计文档风险表）：
```yaml
name: 费用审核助手
type: prompt            # prompt | workflow
config:
  prompt: "请审核以下报销单：{document}"
  variables:
    - {name: document, type: string, required: true}
  model: {model: qwen-max, temperature: 0.0, max_tokens: 2048, seed: null}
workflow: {...}         # workflow 类时必填
```

- [ ] **Step 1: 写失败测试**

`tests/unit/domain/test_importers.py`:
```python
"""WorkbuddyImporter 的单元测试"""
import pytest

from app.domain.errors import SkillImportError
from app.domain.importers import WorkbuddyImporter
from app.domain.spec import SkillType


VALID_YAML = """
name: 费用审核助手
type: prompt
config:
  prompt: "请审核以下报销单：{document}"
  variables:
    - name: document
      type: string
      required: true
  model:
    model: qwen-max
    temperature: 0.0
"""

VALID_WORKFLOW = """
name: 报销流程
type: workflow
workflow:
  nodes: [a, b]
"""


def test_parse_valid_prompt_yaml():
    spec = WorkbuddyImporter().parse(VALID_YAML.encode("utf-8"))
    assert spec.name == "费用审核助手"
    assert spec.skill_type == SkillType.PROMPT
    assert spec.variables[0].name == "document"
    assert spec.model_defaults.model == "qwen-max"


def test_parse_valid_workflow():
    spec = WorkbuddyImporter().parse(VALID_WORKFLOW.encode("utf-8"))
    assert spec.skill_type == SkillType.WORKFLOW
    assert spec.workflow_def == {"nodes": ["a", "b"]}


def test_parse_json_also_works():
    raw = b'{"name": "j", "type": "prompt", "config": {"prompt": "hi {x}", "variables": [{"name": "x"}]}}'
    spec = WorkbuddyImporter().parse(raw)
    assert spec.name == "j"


def test_missing_name_reports_field_error():
    with pytest.raises(SkillImportError) as ei:
        WorkbuddyImporter().parse(b"type: prompt\nconfig:\n  prompt: hi")
    fields = [fe.field for fe in ei.value.field_errors]
    assert "name" in fields


def test_invalid_type_reports_field_error():
    with pytest.raises(SkillImportError) as ei:
        WorkbuddyImporter().parse(b"name: x\ntype: agent\nconfig:\n  prompt: hi")
    assert any(fe.field == "type" for fe in ei.value.field_errors)


def test_prompt_missing_prompt_reports_field_error():
    with pytest.raises(SkillImportError) as ei:
        WorkbuddyImporter().parse(b"name: x\ntype: prompt\nconfig: {}")
    assert any(fe.field == "config.prompt" for fe in ei.value.field_errors)


def test_workflow_missing_def_reports_field_error():
    with pytest.raises(SkillImportError) as ei:
        WorkbuddyImporter().parse(b"name: x\ntype: workflow")
    assert any(fe.field == "workflow" for fe in ei.value.field_errors)


def test_garbage_input_reports_file_error():
    with pytest.raises(SkillImportError) as ei:
        WorkbuddyImporter().parse(b"\xff\xfe{{{ not any format")
    assert ei.value.field_errors[0].field == "file"


def test_spec_validation_wrapped_as_import_error():
    # prompt 引用了未定义变量 {ghost}，应被包装为 SkillImportError
    raw = b'name: x\ntype: prompt\nconfig:\n  prompt: "hi {ghost}"\n'
    with pytest.raises(SkillImportError) as ei:
        WorkbuddyImporter().parse(raw)
    assert ei.value.field_errors[0].field == "spec"
```

- [ ] **Step 2: 运行测试确认失败**

Run: `.venv\Scripts\python -m pytest tests/unit/domain/test_importers.py -v`
Expected: FAIL（`No module named 'app.domain.importers'`）

- [ ] **Step 3: 实现**

`app/domain/importers.py`:
```python
"""skill 文件导入适配器：任何导出格式最终映射为 SkillSpec"""
import json
import logging
from typing import Any, Protocol

import yaml
from pydantic import ValidationError

from app.domain.errors import FieldError, SkillImportError, SkillSpecError
from app.domain.spec import ModelConfig, SkillSpec, SkillType, VariableDef, VariableType

logger = logging.getLogger(__name__)


class SkillImporter(Protocol):
    def parse(self, raw: bytes) -> SkillSpec:
        ...


class WorkbuddyImporter:
    """workbuddy 导出文件导入器（v1 假设结构，见模块 docstring 与设计文档风险表）

    假设导出结构：
        name: str
        type: "prompt" | "workflow"
        config:
          prompt: str              # prompt 类必填
          variables: [{name, type, required, default, description}]
          model: {model, temperature, max_tokens, seed}
        workflow: dict             # workflow 类必填
    映射失败抛 SkillImportError，携带字段级错误明细。
    """

    def parse(self, raw: bytes) -> SkillSpec:
        data = self._load(raw)
        errors: list[FieldError] = []

        name = data.get("name")
        if not name:
            errors.append(FieldError("name", "missing required field", str(name)))

        skill_type = self._map_type(data.get("type", "prompt"), errors)
        config = data.get("config") or {}

        prompt_template: str | None = None
        workflow_def: dict[str, Any] | None = None
        if skill_type == SkillType.PROMPT:
            prompt_template = config.get("prompt")
            if not prompt_template:
                errors.append(
                    FieldError("config.prompt", "missing required field", str(prompt_template))
                )
        else:
            workflow_def = data.get("workflow") or config.get("workflow")
            if not workflow_def:
                errors.append(
                    FieldError("workflow", "missing required field for workflow skill", "")
                )

        variables = self._map_variables(config.get("variables") or [], errors)
        model_defaults = self._map_model(config.get("model") or {}, errors)

        if errors:
            raise SkillImportError(errors)
        try:
            return SkillSpec(
                name=str(name),
                skill_type=skill_type,
                prompt_template=prompt_template,
                workflow_def=workflow_def,
                variables=variables,
                model_defaults=model_defaults,
            )
        except (SkillSpecError, ValidationError) as e:
            logger.debug("spec validation failed after mapping: %s", e)
            raise SkillImportError([FieldError("spec", str(e), "")]) from e

    def _load(self, raw: bytes) -> dict[str, Any]:
        text = raw.decode("utf-8", errors="replace")
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            try:
                data = yaml.safe_load(text)
            except yaml.YAMLError:
                raise SkillImportError(
                    [FieldError("file", "not valid JSON or YAML", text[:200])]
                ) from None
        if not isinstance(data, dict):
            raise SkillImportError(
                [FieldError("file", "top-level must be a mapping", str(type(data)))]
            )
        return data

    def _map_type(self, raw: Any, errors: list[FieldError]) -> SkillType:
        try:
            return SkillType(str(raw))
        except ValueError:
            errors.append(FieldError("type", "must be 'prompt' or 'workflow'", str(raw)))
            return SkillType.PROMPT  # 占位；errors 非空最终会抛 SkillImportError

    def _map_variables(self, raw_list: Any, errors: list[FieldError]) -> list[VariableDef]:
        variables: list[VariableDef] = []
        if not isinstance(raw_list, list):
            errors.append(FieldError("config.variables", "must be a list", str(raw_list)))
            return variables
        for i, item in enumerate(raw_list):
            if not isinstance(item, dict) or not item.get("name"):
                errors.append(
                    FieldError(f"config.variables[{i}].name", "missing required field", str(item))
                )
                continue
            try:
                variables.append(
                    VariableDef(
                        name=str(item["name"]),
                        vtype=VariableType(str(item.get("type", "string"))),
                        required=bool(item.get("required", True)),
                        default=item.get("default"),
                        description=str(item.get("description", "")),
                    )
                )
            except (ValueError, ValidationError) as e:
                errors.append(FieldError(f"config.variables[{i}]", str(e), str(item)))
        return variables

    def _map_model(self, raw: dict[str, Any], errors: list[FieldError]) -> ModelConfig:
        try:
            return ModelConfig(
                model=str(raw.get("model", "unknown")),
                temperature=float(raw.get("temperature", 0.0)),
                max_tokens=int(raw.get("max_tokens", 2048)),
                seed=raw.get("seed"),
            )
        except (TypeError, ValueError, ValidationError) as e:
            errors.append(FieldError("config.model", str(e), str(raw)))
            return ModelConfig(model="unknown")
```

- [ ] **Step 4: 运行测试确认通过**

Run: `.venv\Scripts\python -m pytest tests/unit/domain/test_importers.py -v`
Expected: PASS（9 passed）

- [ ] **Step 5: Commit**

```powershell
git add app/domain/importers.py tests/unit/domain/test_importers.py
git commit -m "feat(domain): add workbuddy importer with field-level errors"
```

---

### Task 6: 规则裁判 RuleJudge

**Files:**
- Create: `app/domain/judge.py`
- Test: `tests/unit/domain/test_rule_judge.py`

**Interfaces:**
- Consumes: 断言模型（Task 3）、`JudgeError`（Task 1）
- Produces:
  - `AssertionResult(BaseModel)`：`type: str`、`passed: bool`、`expected: str = ""`、`actual: str = ""`、`detail: str = ""`
  - `JudgeResult(BaseModel)`：`case_id: str`、`assertions: list[AssertionResult]`、`rules_passed: bool`、`llm_score: float | None`、`llm_reason: str | None`、`passed: bool`、`score: float`、`error: str | None`、`dimensions: dict[str, bool]`
  - `RuleJudge.judge(case: EvalCase, actual_output: str) -> JudgeResult` — 规则断言全部执行、结果全收集（不短路）；断言执行异常记为该条不通过（detail 带原因）

数值断言语义：
- `path=""`：整个输出解析为浮点数；否则按 `.` 分隔的点路径从输出 JSON 中提取
- `op="eq"`：`abs(actual - expected) < 1e-9`
- `op="range"`：`min_value ≤ actual ≤ max_value`（两者可只给一个）
- `op="precision"`：`round(actual, precision) == round(expected, precision)`（财务防小数漂移）

- [ ] **Step 1: 写失败测试**

`tests/unit/domain/test_rule_judge.py`:
```python
"""规则裁判的单元测试：断言矩阵 + 结果全收集"""
from app.domain.case import (
    EvalCase,
    JudgeConfig,
    JsonSchemaAssertion,
    KeywordAssertion,
    NumericAssertion,
    RegexAssertion,
)
from app.domain.judge import RuleJudge


def _case(*assertions, expected: str = "") -> EvalCase:
    return EvalCase(
        id="c1",
        input_text="t",
        expected_output=expected,
        judge_config=JudgeConfig(assertions=list(assertions)),
    )


def test_numeric_eq_pass_and_fail():
    judge = RuleJudge()
    ok = judge.judge(_case(NumericAssertion(op="eq", expected=8)), "8")
    assert ok.rules_passed and ok.score == 1.0
    bad = judge.judge(_case(NumericAssertion(op="eq", expected=8)), "8.01")
    assert not bad.rules_passed and bad.score == 0.0


def test_numeric_precision_ignores_float_noise():
    judge = RuleJudge()
    r = judge.judge(_case(NumericAssertion(op="precision", expected=100.0, precision=2)), "100.004")
    assert r.rules_passed


def test_numeric_range():
    judge = RuleJudge()
    case = _case(NumericAssertion(op="range", min_value=0, max_value=100))
    assert judge.judge(case, "55").rules_passed
    assert not judge.judge(case, "101").rules_passed


def test_numeric_path_extraction_from_json():
    judge = RuleJudge()
    case = _case(NumericAssertion(op="eq", path="data.total", expected=42))
    assert judge.judge(case, '{"data": {"total": 42}}').rules_passed
    missing = judge.judge(case, '{"data": {}}')
    assert not missing.rules_passed
    assert "path" in missing.assertions[0].detail


def test_numeric_non_number_output_fails_assertion():
    judge = RuleJudge()
    r = judge.judge(_case(NumericAssertion(op="eq", expected=1)), "abc")
    assert not r.rules_passed
    assert "not a number" in r.assertions[0].detail


def test_regex_must_match_and_must_not_match():
    judge = RuleJudge()
    must = _case(RegexAssertion(pattern="\\d+"))
    assert judge.judge(must, "答案 42").rules_passed
    assert not judge.judge(must, "无数字").rules_passed
    must_not = _case(RegexAssertion(pattern="错误", must_match=False))
    assert judge.judge(must_not, "正常输出").rules_passed
    assert not judge.judge(must_not, "发生错误").rules_passed


def test_keyword_include_and_exclude():
    judge = RuleJudge()
    inc = _case(KeywordAssertion(keywords=["合规", "通过"], mode="include"))
    assert judge.judge(inc, "审核合规，予以通过").rules_passed
    r = judge.judge(inc, "审核合规")
    assert not r.rules_passed and "通过" in r.assertions[0].detail
    exc = _case(KeywordAssertion(keywords=["违规"], mode="exclude"))
    assert judge.judge(exc, "没有问题").rules_passed
    assert not judge.judge(exc, "存在违规项").rules_passed


def test_json_schema_assertion():
    judge = RuleJudge()
    case = _case(JsonSchemaAssertion(schema={"type": "object", "required": ["total"]}))
    assert judge.judge(case, '{"total": 1}').rules_passed
    assert not judge.judge(case, '{"other": 1}').rules_passed
    not_json = judge.judge(case, "not json")
    assert not not_json.rules_passed
    assert "JSON" in not_json.assertions[0].detail


def test_results_all_collected_no_short_circuit():
    judge = RuleJudge()
    case = _case(
        NumericAssertion(op="eq", expected=1),
        KeywordAssertion(keywords=["must"], mode="include"),
    )
    r = judge.judge(case, "2")
    assert len(r.assertions) == 2
    assert not r.assertions[0].passed
    assert not r.assertions[1].passed


def test_empty_assertions_vacuous_pass():
    r = RuleJudge().judge(_case(), "anything")
    assert r.rules_passed and r.score == 1.0 and r.dimensions == {}


def test_dimensions_tracked_per_assertion():
    judge = RuleJudge()
    case = _case(
        NumericAssertion(op="eq", expected=1),
        JsonSchemaAssertion(schema={"type": "string"}),
    )
    r = judge.judge(case, '"text"')
    assert r.dimensions == {"correctness": False, "format": True}
```

- [ ] **Step 2: 运行测试确认失败**

Run: `.venv\Scripts\python -m pytest tests/unit/domain/test_rule_judge.py -v`
Expected: FAIL（`No module named 'app.domain.judge'`）

- [ ] **Step 3: 实现**

`app/domain/judge.py`:
```python
"""裁判器：裁判结果模型 + 规则裁判（确定性断言）"""
import json
import logging
import re
from typing import Any

import jsonschema
from pydantic import BaseModel, Field

from app.domain.case import (
    Assertion,
    EvalCase,
    JsonSchemaAssertion,
    KeywordAssertion,
    NumericAssertion,
    RegexAssertion,
)
from app.domain.errors import JudgeError

logger = logging.getLogger(__name__)


class AssertionResult(BaseModel):
    """单条断言执行明细：归因分析的数据基础"""

    type: str
    passed: bool
    expected: str = ""
    actual: str = ""
    detail: str = ""


class JudgeResult(BaseModel):
    """单条用例的最终裁判结果"""

    case_id: str
    assertions: list[AssertionResult] = Field(default_factory=list)
    rules_passed: bool = True
    llm_score: float | None = None
    llm_reason: str | None = None
    passed: bool = True
    score: float = 1.0
    error: str | None = None
    dimensions: dict[str, bool] = Field(default_factory=dict)


class RuleJudge:
    """规则裁判：JSON Schema / 正则 / 数值 / 关键字

    断言全部执行、结果全收集（不短路），供归因分析。
    """

    def judge(self, case: EvalCase, actual_output: str) -> JudgeResult:
        assertion_results: list[AssertionResult] = []
        dimensions: dict[str, bool] = {}
        for assertion in case.judge_config.assertions:
            try:
                r = self._check(assertion, actual_output)
            except JudgeError as e:
                logger.debug("assertion failed for case %s: %s", case.id, e)
                r = AssertionResult(type=assertion.type.value, passed=False, detail=str(e))
            assertion_results.append(r)
            dimensions[assertion.dimension] = dimensions.get(assertion.dimension, True) and r.passed
        rules_passed = all(r.passed for r in assertion_results)
        return JudgeResult(
            case_id=case.id,
            assertions=assertion_results,
            rules_passed=rules_passed,
            passed=rules_passed,
            score=1.0 if rules_passed else 0.0,
            dimensions=dimensions,
        )

    def _check(self, assertion: Assertion, actual: str) -> AssertionResult:
        if isinstance(assertion, JsonSchemaAssertion):
            return self._check_json_schema(assertion, actual)
        if isinstance(assertion, RegexAssertion):
            return self._check_regex(assertion, actual)
        if isinstance(assertion, NumericAssertion):
            return self._check_numeric(assertion, actual)
        if isinstance(assertion, KeywordAssertion):
            return self._check_keyword(assertion, actual)
        raise JudgeError(f"unsupported assertion: {type(assertion).__name__}")

    def _check_json_schema(self, a: JsonSchemaAssertion, actual: str) -> AssertionResult:
        try:
            data = json.loads(actual)
        except json.JSONDecodeError as e:
            return AssertionResult(
                type=a.type.value, passed=False,
                expected="valid JSON", actual=actual[:100], detail=f"JSON parse error: {e}",
            )
        try:
            jsonschema.validate(instance=data, schema=a.schema)
        except jsonschema.ValidationError as e:
            return AssertionResult(
                type=a.type.value, passed=False,
                expected=json.dumps(a.schema, ensure_ascii=False)[:100],
                actual=actual[:100], detail=str(e)[:200],
            )
        return AssertionResult(type=a.type.value, passed=True)

    def _check_regex(self, a: RegexAssertion, actual: str) -> AssertionResult:
        matched = re.search(a.pattern, actual) is not None
        passed = matched if a.must_match else not matched
        return AssertionResult(
            type=a.type.value, passed=passed, expected=a.pattern, actual=actual[:100]
        )

    def _check_numeric(self, a: NumericAssertion, actual: str) -> AssertionResult:
        value = self._extract_number(actual, a.path)
        if a.op == "eq":
            if a.expected is None:
                raise JudgeError("numeric eq requires expected")
            passed = abs(value - a.expected) < 1e-9
            return AssertionResult(
                type=a.type.value, passed=passed, expected=str(a.expected), actual=str(value)
            )
        if a.op == "range":
            if a.min_value is None and a.max_value is None:
                raise JudgeError("numeric range requires min_value or max_value")
            lo = a.min_value if a.min_value is not None else float("-inf")
            hi = a.max_value if a.max_value is not None else float("inf")
            passed = lo <= value <= hi
            return AssertionResult(
                type=a.type.value, passed=passed, expected=f"[{lo}, {hi}]", actual=str(value)
            )
        if a.expected is None or a.precision is None:
            raise JudgeError("numeric precision requires expected and precision")
        passed = round(value, a.precision) == round(a.expected, a.precision)
        return AssertionResult(
            type=a.type.value, passed=passed,
            expected=f"{a.expected}@{a.precision}dp", actual=str(value),
        )

    def _extract_number(self, actual: str, path: str) -> float:
        if not path:
            try:
                return float(actual.strip())
            except ValueError as e:
                raise JudgeError(f"output is not a number: {actual[:50]!r}") from e
        try:
            data: Any = json.loads(actual)
        except json.JSONDecodeError as e:
            raise JudgeError(f"output is not JSON but path {path!r} given") from e
        cur = data
        for part in path.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                raise JudgeError(f"path {path!r} not found")
        try:
            return float(cur)
        except (TypeError, ValueError) as e:
            raise JudgeError(f"value at {path!r} is not numeric: {cur!r}") from e

    def _check_keyword(self, a: KeywordAssertion, actual: str) -> AssertionResult:
        if a.mode == "include":
            missing = [k for k in a.keywords if k not in actual]
            return AssertionResult(
                type=a.type.value, passed=not missing,
                expected=f"include {a.keywords}", actual=actual[:100],
                detail=f"missing: {missing}" if missing else "",
            )
        hit = [k for k in a.keywords if k in actual]
        return AssertionResult(
            type=a.type.value, passed=not hit,
            expected=f"exclude {a.keywords}", actual=actual[:100],
            detail=f"found: {hit}" if hit else "",
        )
```

- [ ] **Step 4: 运行测试确认通过**

Run: `.venv\Scripts\python -m pytest tests/unit/domain/test_rule_judge.py -v`
Expected: PASS（11 passed）

- [ ] **Step 5: Commit**

```powershell
git add app/domain/judge.py tests/unit/domain/test_rule_judge.py
git commit -m "feat(domain): add rule judge with assertion matrix"
```

---

### Task 7: LLM 裁判 LLMJudge

**Files:**
- Create: `app/domain/judge_llm.py`
- Test: `tests/unit/domain/test_llm_judge.py`

**Interfaces:**
- Consumes: `ModelGateway`（Task 4）、`EvalCase`/`LLMJudgeConfig`（Task 3）、`GatewayError`/`JudgeError`（Task 1）、`ModelConfig`（Task 2）
- Produces:
  - `LLMJudge(gateway: ModelGateway, config: ModelConfig)`
  - `LLMJudge.judge(case: EvalCase, actual_output: str) -> tuple[float, str]` — 返回 `(score, reason)`；网关异常/输出不可解析抛 `JudgeError`
  - `DEFAULT_RUBRIC: str` — 默认评分 rubric

行为约定：
- rubric 取 `case.judge_config.llm.rubric`（未配置用默认 rubric）；模型取 llm 配置的 `model` 覆盖，否则用构造时的 `config.model`
- judge prompt 强制只输出 JSON：`{"score": 0..1, "reason": "..."}`
- 解析容错：整段非 JSON 时提取 `{...}` 块；score 越界 clamp 到 [0,1]

- [ ] **Step 1: 写失败测试**

`tests/unit/domain/test_llm_judge.py`:
```python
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
```

- [ ] **Step 2: 运行测试确认失败**

Run: `.venv\Scripts\python -m pytest tests/unit/domain/test_llm_judge.py -v`
Expected: FAIL（`No module named 'app.domain.judge_llm'`）

- [ ] **Step 3: 实现**

`app/domain/judge_llm.py`:
```python
"""LLM 裁判：规则盖不住的维度按 rubric 打分，输出强制 JSON"""
import json
import logging
import re

from app.domain.case import EvalCase
from app.domain.errors import GatewayError, JudgeError
from app.domain.gateway import ModelGateway
from app.domain.spec import ModelConfig

logger = logging.getLogger(__name__)

DEFAULT_RUBRIC = (
    "你是评测裁判。对比期望输出与实际输出，从完整性、准确性、表述质量打分。"
    '只输出 JSON：{"score": 0到1之间的小数, "reason": "一句话理由"}'
)
_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)


class LLMJudge:
    """LLM 裁判器：网关调用 + JSON 输出解析"""

    def __init__(self, gateway: ModelGateway, config: ModelConfig) -> None:
        self._gateway = gateway
        self._config = config

    def judge(self, case: EvalCase, actual_output: str) -> tuple[float, str]:
        """返回 (score, reason)；网关异常或输出不可解析抛 JudgeError"""
        llm_cfg = case.judge_config.llm
        rubric = llm_cfg.rubric if llm_cfg else DEFAULT_RUBRIC
        model = (llm_cfg.model if llm_cfg else None) or self._config.model
        cfg = self._config.model_copy(update={"model": model})
        messages = [
            {"role": "system", "content": rubric},
            {
                "role": "user",
                "content": (
                    f"输入:\n{case.input_text}\n\n"
                    f"期望输出:\n{case.expected_output}\n\n"
                    f"实际输出:\n{actual_output}"
                ),
            },
        ]
        try:
            resp = self._gateway.complete(messages, cfg)
        except GatewayError as e:
            raise JudgeError(f"gateway error: {e}") from e
        return self._parse(resp.text)

    def _parse(self, text: str) -> tuple[float, str]:
        candidate = text.strip()
        data: dict | None = None
        try:
            data = json.loads(candidate)
        except json.JSONDecodeError:
            match = _JSON_BLOCK_RE.search(candidate)
            if match:
                try:
                    data = json.loads(match.group(0))
                except json.JSONDecodeError:
                    data = None
        if not isinstance(data, dict):
            raise JudgeError(f"unparseable judge output: {text[:100]!r}")
        try:
            score = float(data["score"])
            reason = str(data.get("reason", ""))
        except (KeyError, TypeError, ValueError) as e:
            raise JudgeError(f"judge output missing fields: {text[:100]!r}") from e
        return min(max(score, 0.0), 1.0), reason
```

- [ ] **Step 4: 运行测试确认通过**

Run: `.venv\Scripts\python -m pytest tests/unit/domain/test_llm_judge.py -v`
Expected: PASS（3 passed）

- [ ] **Step 5: Commit**

```powershell
git add app/domain/judge_llm.py tests/unit/domain/test_llm_judge.py
git commit -m "feat(domain): add LLM judge with JSON output parsing"
```

---

### Task 8: 组合裁判 CompositeJudge

**Files:**
- Modify: `app/domain/judge.py`（追加 `CompositeJudge`，文件顶部 import 调整）
- Test: `tests/unit/domain/test_composite_judge.py`

**Interfaces:**
- Consumes: `RuleJudge`/`JudgeResult`（Task 6）、`LLMJudge`（Task 7）
- Produces:
  - `CompositeJudge(rule_judge: RuleJudge, llm_judge: LLMJudge | None = None)`
  - `CompositeJudge.judge(case: EvalCase, actual_output: str) -> JudgeResult`

行为约定（对应设计文档第 6 节"短路"与"judge 成本"）：
- 规则全过 **且** 用例配了 llm 裁判 **且** 组合裁判持有 llm_judge → 调 LLM；否则只返回规则结果
- LLM 分 ≥ 用例 threshold → 通过；最终 `score = llm_score`（规则只过则为 1.0/0.0）
- LLM 裁判抛 `JudgeError` → `passed=False`、`error="judge_error"`、`llm_reason` 记原因，不静默

- [ ] **Step 1: 写失败测试**

`tests/unit/domain/test_composite_judge.py`:
```python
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
```

- [ ] **Step 2: 运行测试确认失败**

Run: `.venv\Scripts\python -m pytest tests/unit/domain/test_composite_judge.py -v`
Expected: FAIL（`ImportError: cannot import name 'CompositeJudge'`）

- [ ] **Step 3: 实现**

在 `app/domain/judge.py` 文件末尾追加：

```python
class CompositeJudge:
    """组合裁判：规则全过才调 LLM 裁判（短路）；异常显式标注不静默"""

    def __init__(self, rule_judge: RuleJudge, llm_judge: "LLMJudge | None" = None) -> None:
        self._rule_judge = rule_judge
        self._llm_judge = llm_judge

    def judge(self, case: EvalCase, actual_output: str) -> JudgeResult:
        result = self._rule_judge.judge(case, actual_output)
        llm_cfg = case.judge_config.llm
        if not (result.rules_passed and self._llm_judge and llm_cfg):
            return result
        try:
            assert self._llm_judge is not None
            score, reason = self._llm_judge.judge(case, actual_output)
        except JudgeError as e:
            logger.warning("llm judge failed for case %s: %s", case.id, e)
            result.passed = False
            result.error = "judge_error"
            result.llm_reason = str(e)
            return result
        result.llm_score = score
        result.llm_reason = reason
        result.passed = score >= case.judge_config.threshold
        result.score = score
        result.dimensions[llm_cfg.dimension] = result.passed
        return result
```

并在 `app/domain/judge.py` 顶部 import 区追加（放在现有 import 之后）：

```python
from app.domain.judge_llm import LLMJudge  # noqa: E402  （文件尾部 CompositeJudge 使用）
```

- [ ] **Step 4: 运行测试确认通过**

Run: `.venv\Scripts\python -m pytest tests/unit/domain/test_composite_judge.py -v`
Expected: PASS（6 passed）

- [ ] **Step 5: Commit**

```powershell
git add app/domain/judge.py tests/unit/domain/test_composite_judge.py
git commit -m "feat(domain): add composite judge with short-circuit and error marking"
```

---

### Task 9: 双轨执行器（本地重放 + 对照组）

**Files:**
- Create: `app/domain/runner.py`
- Test: `tests/unit/domain/test_runner.py`

**Interfaces:**
- Consumes: `ModelGateway`（Task 4）、`SkillSpec`/`ModelConfig`/`fill_template`（Task 2）、`EvalCase`（Task 3）、`GatewayError`/`SkillSpecError`（Task 1）
- Produces:
  - `CaseExecution(BaseModel)`：`case_id`、`actual_output: str = ""`、`error: str | None`、`latency_ms: int = 0`、`prompt_tokens: int = 0`、`completion_tokens: int = 0`
  - `Runner(Protocol)`：`execute(spec: SkillSpec | None, case: EvalCase, cfg: ModelConfig) -> CaseExecution`
  - `LocalReplayRunner(gateway)` — prompt 类平台内重放：`spec=None` 返回 `error="spec_required"`；缺必填变量返回 `error="missing_variable:<name>"`；网关异常返回 `error="gateway_error:..."`
  - `ControlRunner(gateway)` — 裸模型对照组：直接以 `case.input_text` 调网关

- [ ] **Step 1: 写失败测试**

`tests/unit/domain/test_runner.py`:
```python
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
```

- [ ] **Step 2: 运行测试确认失败**

Run: `.venv\Scripts\python -m pytest tests/unit/domain/test_runner.py -v`
Expected: FAIL（`No module named 'app.domain.runner'`）

- [ ] **Step 3: 实现**

`app/domain/runner.py`:
```python
"""双轨执行器：prompt 类平台内重放 + 裸模型对照组"""
import logging
from typing import Protocol

from pydantic import BaseModel

from app.domain.case import EvalCase
from app.domain.errors import GatewayError, SkillSpecError
from app.domain.gateway import ModelGateway
from app.domain.spec import ModelConfig, SkillSpec, fill_template

logger = logging.getLogger(__name__)


class CaseExecution(BaseModel):
    """单用例执行结果（裁判器的输入）"""

    case_id: str
    actual_output: str = ""
    error: str | None = None
    latency_ms: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0


class Runner(Protocol):
    def execute(self, spec: SkillSpec | None, case: EvalCase, cfg: ModelConfig) -> CaseExecution:
        ...


def _call_gateway(
    gateway: ModelGateway, case_id: str, messages: list[dict[str, str]], cfg: ModelConfig
) -> CaseExecution:
    """统一网关调用：异常记 error，不抛出"""
    try:
        resp = gateway.complete(messages, cfg)
    except GatewayError as e:
        logger.warning("gateway call failed for case %s: %s", case_id, e)
        return CaseExecution(case_id=case_id, error=f"gateway_error:{e}")
    return CaseExecution(
        case_id=case_id,
        actual_output=resp.text,
        latency_ms=resp.latency_ms,
        prompt_tokens=resp.prompt_tokens,
        completion_tokens=resp.completion_tokens,
    )


class LocalReplayRunner:
    """prompt 类 skill 的平台内重放：变量填充 → 调网关 → 收输出"""

    def __init__(self, gateway: ModelGateway) -> None:
        self._gateway = gateway

    def execute(self, spec: SkillSpec | None, case: EvalCase, cfg: ModelConfig) -> CaseExecution:
        if spec is None:
            return CaseExecution(case_id=case.id, error="spec_required")
        try:
            prompt = self._fill(spec, case)
        except SkillSpecError as e:
            logger.warning("case %s variable fill failed: %s", case.id, e)
            return CaseExecution(case_id=case.id, error=str(e))
        return _call_gateway(self._gateway, case.id, [{"role": "user", "content": prompt}], cfg)

    def _fill(self, spec: SkillSpec, case: EvalCase) -> str:
        values = dict(case.context)
        for var in spec.variables:
            if var.name in values:
                continue
            if var.required:
                raise SkillSpecError(f"missing_variable:{var.name}")
            if var.default is not None:
                values[var.name] = var.default
        return fill_template(spec.prompt_template or "", values)


class ControlRunner:
    """对照组执行器：裸模型直问（忽略 spec 与 context）"""

    def __init__(self, gateway: ModelGateway) -> None:
        self._gateway = gateway

    def execute(self, spec: SkillSpec | None, case: EvalCase, cfg: ModelConfig) -> CaseExecution:
        return _call_gateway(
            self._gateway, case.id, [{"role": "user", "content": case.input_text}], cfg
        )
```

- [ ] **Step 4: 运行测试确认通过**

Run: `.venv\Scripts\python -m pytest tests/unit/domain/test_runner.py -v`
Expected: PASS（5 passed）

- [ ] **Step 5: Commit**

```powershell
git add app/domain/runner.py tests/unit/domain/test_runner.py
git commit -m "feat(domain): add local replay and control runners"
```

---

### Task 10: workflow 清单生成与结果文件解析

**Files:**
- Create: `app/domain/manifest.py`
- Test: `tests/unit/domain/test_manifest.py`

**Interfaces:**
- Consumes: `EvalCase`（Task 3）、`ManifestError`（Task 1）
- Produces:
  - `build_manifest(run_id: str, cases: list[EvalCase]) -> str` — CSV，列：`run_id,case_id,input_text,context_json`（context 序列化为 JSON，ensure_ascii=False）
  - `ExternalResult(BaseModel)`：`case_id: str`、`actual_output: str`
  - `parse_result_file(content: str, expected_run_id: str, known_case_ids: set[str] | None = None) -> list[ExternalResult]`
  - 校验：空文件/缺列 → `ManifestError`；任一 run_id 不匹配 → `ManifestError`；传了 known_case_ids 且出现未知 id → `ManifestError`

- [ ] **Step 1: 写失败测试**

`tests/unit/domain/test_manifest.py`:
```python
"""workflow 清单与结果文件的单元测试"""
import pytest

from app.domain.case import EvalCase
from app.domain.errors import ManifestError
from app.domain.manifest import build_manifest, parse_result_file


def _cases() -> list[EvalCase]:
    return [
        EvalCase(id="c1", input_text="问题一", context={"doc": "A"}),
        EvalCase(id="c2", input_text="问题二", context={}),
    ]


def test_build_manifest_csv_roundtrip():
    content = build_manifest("run-1", _cases())
    rows = content.strip().splitlines()
    assert rows[0] == "run_id,case_id,input_text,context_json"
    assert len(rows) == 3
    assert rows[1].startswith("run-1,c1,问题一,")


def test_parse_result_file_ok():
    content = "run_id,case_id,actual_output\nrun-1,c1,结果一\nrun-1,c2,结果二\n"
    results = parse_result_file(content, "run-1", {"c1", "c2"})
    assert [r.case_id for r in results] == ["c1", "c2"]
    assert results[0].actual_output == "结果一"


def test_parse_rejects_wrong_run_id():
    content = "run_id,case_id,actual_output\nrun-2,c1,结果\n"
    with pytest.raises(ManifestError, match="run_id mismatch"):
        parse_result_file(content, "run-1", {"c1"})


def test_parse_rejects_unknown_case_ids():
    content = "run_id,case_id,actual_output\nrun-1,ghost,结果\n"
    with pytest.raises(ManifestError, match="unknown case_ids"):
        parse_result_file(content, "run-1", {"c1"})


def test_parse_rejects_missing_columns():
    with pytest.raises(ManifestError, match="missing columns"):
        parse_result_file("run_id,case_id\nrun-1,c1\n", "run-1")


def test_parse_rejects_empty_file():
    with pytest.raises(ManifestError, match="empty"):
        parse_result_file("", "run-1")
```

- [ ] **Step 2: 运行测试确认失败**

Run: `.venv\Scripts\python -m pytest tests/unit/domain/test_manifest.py -v`
Expected: FAIL（`No module named 'app.domain.manifest'`）

- [ ] **Step 3: 实现**

`app/domain/manifest.py`:
```python
"""workflow 双轨：待执行清单生成 + 结果文件解析校验"""
import csv
import io
import json
import logging

from pydantic import BaseModel

from app.domain.case import EvalCase
from app.domain.errors import ManifestError

logger = logging.getLogger(__name__)

_HEADER = ["run_id", "case_id", "input_text", "context_json"]


class ExternalResult(BaseModel):
    """workbuddy 侧跑完后回传的单条结果"""

    case_id: str
    actual_output: str


def build_manifest(run_id: str, cases: list[EvalCase]) -> str:
    """生成 workflow 类 skill 的待执行清单（CSV）"""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(_HEADER)
    for case in cases:
        writer.writerow([run_id, case.id, case.input_text, json.dumps(case.context, ensure_ascii=False)])
    return buf.getvalue()


def parse_result_file(
    content: str, expected_run_id: str, known_case_ids: set[str] | None = None
) -> list[ExternalResult]:
    """解析结果文件并校验：run_id 必须一致，case_id 必须在已知集合内"""
    reader = csv.DictReader(io.StringIO(content))
    rows = list(reader)
    if not rows:
        raise ManifestError("empty result file")
    if not reader.fieldnames or not {"run_id", "case_id", "actual_output"} <= set(reader.fieldnames):
        raise ManifestError(f"missing columns: expected run_id,case_id,actual_output; got {reader.fieldnames}")
    bad_run = [r for r in rows if r.get("run_id") != expected_run_id]
    if bad_run:
        raise ManifestError(
            f"run_id mismatch: expected {expected_run_id!r}, got {bad_run[0].get('run_id')!r}"
        )
    results = [ExternalResult(case_id=r["case_id"], actual_output=r["actual_output"]) for r in rows]
    if known_case_ids is not None:
        unknown = [r.case_id for r in results if r.case_id not in known_case_ids]
        if unknown:
            raise ManifestError(f"unknown case_ids: {unknown[:5]}")
    return results
```

- [ ] **Step 4: 运行测试确认通过**

Run: `.venv\Scripts\python -m pytest tests/unit/domain/test_manifest.py -v`
Expected: PASS（6 passed）

- [ ] **Step 5: Commit**

```powershell
git add app/domain/manifest.py tests/unit/domain/test_manifest.py
git commit -m "feat(domain): add workflow manifest builder and result parser"
```

---

### Task 11: 聚合评分 Scorer

**Files:**
- Create: `app/domain/scorer.py`
- Test: `tests/unit/domain/test_scorer.py`

**Interfaces:**
- Consumes: `JudgeResult`（Task 6）、`ScorerError`（Task 1）
- Produces:
  - `DimensionScore(BaseModel)`：`name: str`、`score: float`、`weight: float`
  - `EvalReport(BaseModel)`：`run_id: str`、`total_score: float`、`pass_rate: float`、`dimension_scores: list[DimensionScore]`、`total_cases: int`、`passed_cases: int`
  - `aggregate(run_id: str, results: list[JudgeResult], weights: dict[str, float] | None = None) -> EvalReport` — 空列表抛 `ScorerError`

聚合语义：
- `total_score` = 各用例 score 均值；`pass_rate` = passed 占比
- 维度分 = 该维度下用例 score 均值（一条用例可贡献多个维度）；`weight` 取 weights 参数，缺省 1.0
- 无维度标记的用例只进总分/通过率，不进维度分

- [ ] **Step 1: 写失败测试**

`tests/unit/domain/test_scorer.py`:
```python
"""聚合评分的单元测试"""
import pytest

from app.domain.errors import ScorerError
from app.domain.judge import JudgeResult
from app.domain.scorer import aggregate


def _result(case_id: str, passed: bool, score: float, dimensions: dict) -> JudgeResult:
    return JudgeResult(case_id=case_id, passed=passed, score=score, dimensions=dimensions)


def test_aggregate_basic_math():
    results = [
        _result("c1", True, 1.0, {"correctness": True}),
        _result("c2", False, 0.0, {"correctness": False}),
    ]
    report = aggregate("run-1", results)
    assert report.total_cases == 2
    assert report.passed_cases == 1
    assert report.total_score == 0.5
    assert report.pass_rate == 0.5
    assert [(d.name, d.score, d.weight) for d in report.dimension_scores] == [
        ("correctness", 0.5, 1.0)
    ]


def test_aggregate_weights_applied():
    results = [_result("c1", True, 0.8, {"quality": True})]
    report = aggregate("run-1", results, weights={"quality": 2.5})
    assert report.dimension_scores[0].weight == 2.5


def test_case_without_dimensions_only_counts_in_totals():
    results = [
        _result("c1", True, 1.0, {"correctness": True}),
        _result("c2", False, 0.0, {}),
    ]
    report = aggregate("run-1", results)
    assert report.total_score == 0.5
    assert [(d.name, d.score) for d in report.dimension_scores] == [("correctness", 1.0)]


def test_empty_results_raise():
    with pytest.raises(ScorerError, match="no results"):
        aggregate("run-1", [])
```

- [ ] **Step 2: 运行测试确认失败**

Run: `.venv\Scripts\python -m pytest tests/unit/domain/test_scorer.py -v`
Expected: FAIL（`No module named 'app.domain.scorer'`）

- [ ] **Step 3: 实现**

`app/domain/scorer.py`:
```python
"""聚合评分：总分、通过率、维度分（各保留 4 位小数）"""
import logging

from pydantic import BaseModel

from app.domain.errors import ScorerError
from app.domain.judge import JudgeResult

logger = logging.getLogger(__name__)


class DimensionScore(BaseModel):
    name: str
    score: float
    weight: float


class EvalReport(BaseModel):
    """一次评测 Run 的聚合报告（domain 产物，上层可再物化落库）"""

    run_id: str
    total_score: float
    pass_rate: float
    dimension_scores: list[DimensionScore]
    total_cases: int
    passed_cases: int


def aggregate(
    run_id: str, results: list[JudgeResult], weights: dict[str, float] | None = None
) -> EvalReport:
    if not results:
        raise ScorerError("no results to aggregate")
    total = len(results)
    passed = sum(1 for r in results if r.passed)
    total_score = sum(r.score for r in results) / total

    dim_groups: dict[str, list[float]] = {}
    for r in results:
        for dim in r.dimensions:
            dim_groups.setdefault(dim, []).append(r.score)
    dim_scores = [
        DimensionScore(
            name=dim,
            score=round(sum(scores) / len(scores), 4),
            weight=(weights or {}).get(dim, 1.0),
        )
        for dim, scores in sorted(dim_groups.items())
    ]
    return EvalReport(
        run_id=run_id,
        total_score=round(total_score, 4),
        pass_rate=round(passed / total, 4),
        dimension_scores=dim_scores,
        total_cases=total,
        passed_cases=passed,
    )
```

- [ ] **Step 4: 运行测试确认通过**

Run: `.venv\Scripts\python -m pytest tests/unit/domain/test_scorer.py -v`
Expected: PASS（4 passed）

- [ ] **Step 5: Commit**

```powershell
git add app/domain/scorer.py tests/unit/domain/test_scorer.py
git commit -m "feat(domain): add score aggregation"
```

---

### Task 12: 对比（版本回归 + A/B 对照）

**Files:**
- Create: `app/domain/compare.py`
- Test: `tests/unit/domain/test_compare.py`

**Interfaces:**
- Consumes: `JudgeResult`（Task 6）
- Produces:
  - `CaseDiff(BaseModel)`：`case_id`、`baseline_passed`、`current_passed`、`baseline_score`、`current_score`、`regression: bool`
  - `RegressionReport(BaseModel)`：`diffs: list[CaseDiff]`、`regression_count: int`、`ok: bool`
  - `compare_baseline(current: list[JudgeResult], baseline: list[JudgeResult], score_drop_threshold: float = 0.1) -> RegressionReport` — 只对比两边都有的 case_id；回归 = (基线过现挂) 或 (分数降幅 > 阈值)
  - `ABDelta(BaseModel)`：`skill_total`、`control_total`、`delta_total`、`skill_pass_rate`、`control_pass_rate`、`delta_pass_rate`
  - `compare_control(skill: list[JudgeResult], control: list[JudgeResult]) -> ABDelta` — 空列表按 0.0 计

- [ ] **Step 1: 写失败测试**

`tests/unit/domain/test_compare.py`:
```python
"""版本回归与 A/B 对照的单元测试"""
from app.domain.compare import compare_baseline, compare_control
from app.domain.judge import JudgeResult


def _r(case_id: str, passed: bool, score: float) -> JudgeResult:
    return JudgeResult(case_id=case_id, passed=passed, score=score, rules_passed=passed)


def test_baseline_no_regression():
    current = [_r("c1", True, 1.0), _r("c2", False, 0.0)]
    report = compare_baseline(current, list(current))
    assert report.ok and report.regression_count == 0
    assert len(report.diffs) == 2


def test_baseline_detects_passed_flip():
    baseline = [_r("c1", True, 1.0)]
    current = [_r("c1", False, 0.0)]
    report = compare_baseline(current, baseline)
    assert not report.ok and report.diffs[0].regression


def test_baseline_detects_score_drop_beyond_threshold():
    baseline = [_r("c1", True, 0.9)]
    current = [_r("c1", True, 0.75)]  # 降幅 0.15 > 默认阈值 0.1，仍通过但劣化
    report = compare_baseline(current, baseline)
    assert not report.ok
    assert report.diffs[0].current_passed  # 未翻转，纯分数劣化


def test_baseline_ignores_unknown_case_ids():
    baseline = [_r("c1", True, 1.0)]
    current = [_r("c1", True, 1.0), _r("new", False, 0.0)]
    report = compare_baseline(current, baseline)
    assert len(report.diffs) == 1


def test_control_delta_math():
    skill = [_r("c1", True, 1.0), _r("c2", False, 0.0)]
    control = [_r("c1", False, 0.0), _r("c2", False, 0.0)]
    delta = compare_control(skill, control)
    assert delta.skill_total == 0.5 and delta.control_total == 0.0
    assert delta.delta_total == 0.5
    assert delta.skill_pass_rate == 0.5 and delta.control_pass_rate == 0.0
    assert delta.delta_pass_rate == 0.5


def test_control_empty_lists_are_zero():
    delta = compare_control([], [])
    assert delta.skill_total == 0.0 and delta.delta_total == 0.0
```

- [ ] **Step 2: 运行测试确认失败**

Run: `.venv\Scripts\python -m pytest tests/unit/domain/test_compare.py -v`
Expected: FAIL（`No module named 'app.domain.compare'`）

- [ ] **Step 3: 实现**

`app/domain/compare.py`:
```python
"""对比：版本回归（vs 基线 run）与 A/B 对照（vs 裸模型组）"""
import logging

from pydantic import BaseModel

from app.domain.judge import JudgeResult

logger = logging.getLogger(__name__)


class CaseDiff(BaseModel):
    case_id: str
    baseline_passed: bool
    current_passed: bool
    baseline_score: float
    current_score: float
    regression: bool


class RegressionReport(BaseModel):
    diffs: list[CaseDiff]
    regression_count: int
    ok: bool


def compare_baseline(
    current: list[JudgeResult],
    baseline: list[JudgeResult],
    score_drop_threshold: float = 0.1,
) -> RegressionReport:
    """逐用例对比基线：passed 翻转（基线过现挂）或分数降幅超阈值记回归"""
    base_by_id = {r.case_id: r for r in baseline}
    diffs: list[CaseDiff] = []
    for r in current:
        b = base_by_id.get(r.case_id)
        if b is None:
            continue
        regression = (b.passed and not r.passed) or (b.score - r.score > score_drop_threshold)
        diffs.append(
            CaseDiff(
                case_id=r.case_id,
                baseline_passed=b.passed,
                current_passed=r.passed,
                baseline_score=b.score,
                current_score=r.score,
                regression=regression,
            )
        )
    count = sum(1 for d in diffs if d.regression)
    return RegressionReport(diffs=diffs, regression_count=count, ok=count == 0)


class ABDelta(BaseModel):
    skill_total: float
    control_total: float
    delta_total: float
    skill_pass_rate: float
    control_pass_rate: float
    delta_pass_rate: float


def compare_control(skill: list[JudgeResult], control: list[JudgeResult]) -> ABDelta:
    """skill 组 vs 裸模型对照组的增益 delta"""

    def stats(results: list[JudgeResult]) -> tuple[float, float]:
        if not results:
            return 0.0, 0.0
        n = len(results)
        total = sum(r.score for r in results) / n
        rate = sum(1 for r in results if r.passed) / n
        return round(total, 4), round(rate, 4)

    skill_total, skill_rate = stats(skill)
    control_total, control_rate = stats(control)
    return ABDelta(
        skill_total=skill_total,
        control_total=control_total,
        delta_total=round(skill_total - control_total, 4),
        skill_pass_rate=skill_rate,
        control_pass_rate=control_rate,
        delta_pass_rate=round(skill_rate - control_rate, 4),
    )
```

- [ ] **Step 4: 运行测试确认通过**

Run: `.venv\Scripts\python -m pytest tests/unit/domain/test_compare.py -v`
Expected: PASS（6 passed）

- [ ] **Step 5: Commit**

```powershell
git add app/domain/compare.py tests/unit/domain/test_compare.py
git commit -m "feat(domain): add baseline regression and AB comparison"
```

---

### Task 13: 引擎自证 Golden 测试

**Files:**
- Create: `tests/golden/__init__.py`（空）
- Create: `tests/golden/test_engine_golden.py`

**Interfaces:**
- Consumes: 前面全部任务（端到端串联）
- Produces: 全引擎已知答案自证——已知 skill + 已知用例 + 确定性伪网关，聚合分数/A-B delta/回归结论必须与手算值完全一致

- [ ] **Step 1: 写失败测试**

`tests/golden/test_engine_golden.py`:
```python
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
```

- [ ] **Step 2: 运行测试确认失败**

Run: `.venv\Scripts\python -m pytest tests/golden/test_engine_golden.py -v`
Expected: FAIL（`No module named 'tests.golden'` 或 import 错误）

- [ ] **Step 3: 实现（补空包标记即可跑通）**

`tests/golden/__init__.py`：空文件。

`tests/__init__.py`、`tests/unit/__init__.py`、`tests/unit/domain/__init__.py` 已在 Task 1 创建；若缺失则补空文件。

- [ ] **Step 4: 全量测试确认通过**

Run: `.venv\Scripts\python -m pytest -v`
Expected: 全部 PASS（Task 1-13 共 72 个测试）

- [ ] **Step 5: Commit**

```powershell
git add tests/golden/
git commit -m "test(domain): add golden end-to-end engine self-certification"
```

---

## Self-Review 记录

- **Spec 覆盖**：设计文档第 5 节域模型（SkillSpec/EvalCase/JudgeConfig）→ Task 2/3；第 6 节混合裁判与短路 → Task 6/7/8；第 7 节双轨（本地重放/清单/结果合并）→ Task 9/10 + Task 5 导入；A/B 与回归 → Task 12；第 11 节引擎自证 → Task 13。Phase 2-4 内容按路线图另行出计划。
- **Placeholder 扫描**：无 TBD/TODO/"适当处理"；所有代码步骤含完整可运行代码。
- **类型一致性**：`JudgeResult(case_id, score, passed, dimensions)` 在 Task 6 定义、Task 8/11/12/13 消费一致；`ModelGateway.complete` 签名 Task 4 定义、Task 7/9 消费一致；`EvalCase.judge_config` Task 3 定义、Task 6/7/8 消费一致；`Assertion` 联合类型 Task 3 定义、Task 6 消费一致。
