# SkillHub — Skill 评测与回归基线平台

> 让每一次 skill 改动都可评测、可回归、可证明增益。

[![Python](https://img.shields.io/badge/Python-3.11%2B-blue)](https://www.python.org/)
[![Tests](https://img.shields.io/badge/tests-90%20passed-brightgreen)]()
[![Phase 1](https://img.shields.io/badge/phase-1%20%E2%80%94%20domain%20engine-orange)]()

面向企业 skill（workbuddy）体系的评测与回归基线平台。回答业务最关心的三个问题：

1. **改坏了吗？** —— 新版本 vs 基线版本，逐用例回归对比，回归点定位到单条用例
2. **有用吗？** —— skill 组 vs 裸模型对照组，逐维度增益报告，用数据证明 skill 价值
3. **凭什么？** —— 每个用例结果携带完整复现包（渲染 prompt、变量、原始输出、用量、裁判明细），一键重放验证

> **背景**：财务部 workbuddy skill 长期"开发即使用"——无评测、无回归、无对照，prompt 改动靠手感。本仓库从引擎内核做起，逐步演进到全栈 Web 平台。

## 核心能力

| 能力 | 说明 |
|---|---|
| 混合裁判 | 规则断言矩阵（数值 / 正则 / 关键词 / JSON Schema）为主，LLM 裁判兜底；规则全过即短路，裁判成本可控 |
| 裸模型对照组 | 同模型、同输入、零 prompt 泄漏的对照执行，skill 增益可量化、不可抵赖 |
| 版本回归对比 | 逐用例 passed 翻转 + 分数降幅双阈值检测；基线侧缺失用例计数可见 |
| 双轨执行 | prompt 类平台内重放；workflow 类清单导出 → 外部执行 → 结果文件五道校验闸回传 |
| passed 门控聚合 | 失败用例（含裁判出错）计 0 分且保留在分母，基线数字不虚高 |
| 一键复跑 | 复现一致性由 golden 测试钉死：同输入两轮逐字段相等 |

## 架构

纯 Python 领域内核，零框架、零数据库，依赖仅 `pydantic / PyYAML / jsonschema / pytest`。

```
skill 文件 (YAML/JSON)                          golden dataset
        │                                            │
        ▼                                            ▼
 WorkbuddyImporter                            EvalCase + JudgeConfig
 (字段级错误明细)                            (断言矩阵 / LLM rubric / 阈值)
        │                                            │
        └──────────────► LocalReplayRunner ◄─────────┘
                       (prompt 平台内重放)
                                 │ CaseExecution (复现包)
        ControlRunner            ▼
        (裸模型对照)      CompositeJudge ──► JudgeResult
                                 │
                          Scorer.aggregate
                          (passed 门控)
                                 │ EvalReport
              ┌──────────────────┼──────────────────┐
              ▼                  ▼                  ▼
      compare_baseline    compare_control      复跑 / 归档
      (版本回归 diff)     (逐维度增益 delta)
```

```
app/domain/
├── spec.py        # SkillSpec 规范模型（模板 / 变量 / 模型配置）
├── case.py        # EvalCase 评测用例 + 断言判别联合
├── gateway.py     # ModelGateway 协议（企业网关只需实现一个方法）
├── importers.py   # workbuddy 文件导入适配器
├── judge.py       # 规则裁判 + CompositeJudge 组合裁判
├── judge_llm.py   # LLM 兜底裁判（JSON 输出容错解析）
├── runner.py      # 双轨执行器（prompt 重放 / 裸模型对照）
├── manifest.py    # workflow 清单导出 + 结果文件解析校验
├── scorer.py      # passed 门控聚合 → EvalReport
├── compare.py     # 回归对比 / 对照增益
└── errors.py      # 领域异常体系（信任边界抛错，执行路径记错）
```

## 快速开始

要求 Python 3.11+。

```bash
pip install -r requirements.txt
pytest -q          # 90 个测试应全绿
```

最小完整示例（ golden 测试的精简版，可直接运行 ）：

```python
from app.domain.case import EvalCase, JudgeConfig, NumericAssertion
from app.domain.compare import compare_baseline, compare_control
from app.domain.judge import CompositeJudge, RuleJudge
from app.domain.runner import ControlRunner, LocalReplayRunner
from app.domain.scorer import aggregate
from app.domain.spec import ModelConfig, SkillSpec, SkillType, VariableDef, VariableType

spec = SkillSpec(
    name="adder",
    skill_type=SkillType.PROMPT,
    prompt_template="计算{a}加{b}，只输出数字",
    variables=[
        VariableDef(name="a", vtype=VariableType.NUMBER, required=True),
        VariableDef(name="b", vtype=VariableType.NUMBER, required=True),
    ],
    model_defaults=ModelConfig(model="qwen-max"),
)

case = EvalCase(
    id="c1",
    input_text="3加5等于几",
    context={"a": 3, "b": 5},
    judge_config=JudgeConfig(assertions=[NumericAssertion(op="eq", expected=8)]),
)

# 1. 执行：skill 重放 + 裸模型对照
runner = LocalReplayRunner(gateway)          # gateway 为实现 ModelGateway 协议的实例
skill_result = runner.execute(spec, case, spec.model_defaults)
control_result = ControlRunner(gateway).execute(None, case, spec.model_defaults)

# 2. 裁判
judge = CompositeJudge(RuleJudge())          # 规则全过短路；需 LLM 兜底时传第二个参数
skill = judge.judge(case, skill_result.actual_output)
control = judge.judge(case, control_result.actual_output)

# 3. 聚合与对比
report = aggregate("run-001", [skill])
ab = compare_control([skill], [control])     # delta > 0 ⇒ skill 有增益
regression = compare_baseline(current, baseline)  # ok=False ⇒ 存在回归
```

### 接入企业模型网关

引擎不绑定任何 SDK，实现 `ModelGateway` 协议即可（OpenAI 兼容网关约 30 行）：

```python
import time
from app.domain.gateway import GatewayResponse, ModelGateway

class EnterpriseGateway(ModelGateway):
    def __init__(self, client):            # openai.OpenAI 兼容客户端
        self._client = client

    def complete(self, messages, config):  # config: ModelConfig
        started = time.monotonic()
        resp = self._client.chat.completions.create(
            model=config.model,
            messages=messages,
            temperature=config.temperature,
            max_tokens=config.max_tokens,
        )
        return GatewayResponse(
            text=resp.choices[0].message.content or "",
            latency_ms=int((time.monotonic() - started) * 1000),
            prompt_tokens=resp.usage.prompt_tokens,
            completion_tokens=resp.usage.completion_tokens,
        )
```

## 测试

```bash
pytest -q
```

- 84 个单元 / 集成测试：断言矩阵、聚合数学、对比语义、导入映射、清单校验、错误隔离
- 2 个 golden 端到端自证：已知答案的 skill 跑出的分数必须等于手算值；同输入两轮逐字段相等
- 1 个已知的 cosmetic warning（`JsonSchemaAssertion.schema` 字段遮蔽 pydantic 旧方法，属契约键不可改名）

## 路线图

| Phase | 内容 | 状态 |
|---|---|---|
| **1 领域引擎内核** | 本仓库：导入 / 裁判 / 执行 / 聚合 / 对比，纯 Python 零框架 | ✅ 已交付 |
| **2 持久化 + Web** | SQLite + FastAPI + Jinja2/HTMX；reviewer 零工程操作的评测页面；run 编排；`CaseExecution.error` 物化规则与 `rendered_prompt` 复现包落地 | 计划中 |
| **3 数据集与集成** | golden 数据集管理（日志回放种子 + 人工标注）、版本快照与 diff、workflow 结果回传 UI | 计划中 |
| **4 EDD 调优闭环** | 半自动调优 loop：平台出建议草稿 → engineer 确认 → 自动重跑 | 规划中 |

## 设计文档

| 文档 | 位置 |
|---|---|
| 平台设计（10 条关键决策、双轨制、混合裁判） | [`docs/superpowers/specs/2026-12-24-skill-eval-platform-design.md`](docs/superpowers/specs/2026-12-24-skill-eval-platform-design.md) |
| Phase 1 实施计划（13 任务全代码） | [`docs/superpowers/plans/2026-12-24-phase1-domain-engine.md`](docs/superpowers/plans/2026-12-24-phase1-domain-engine.md) |

## 工程规范

- Python 3.11+，全量 type hints；标识符英文、注释与文档中文
- Pydantic v2；`logging` 模块，禁止 `print` 调试；禁止裸 `except`
- 提交信息英文、简洁明确（`feat(domain): ...` / `fix(domain): ...`）
- 变更经独立审查后合入：13 任务 × 独立 subagent 审查 + 7 轮修复循环 + 全分支终审，全部关闭

## License

内部项目，暂未开源。
