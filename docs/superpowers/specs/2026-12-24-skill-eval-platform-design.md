# Skill 评测与回归基线平台 —— 设计文档

- 日期：2026-12-24
- 状态：已确认（设计五节均已获得确认）
- 作者：dengmingcheng + AI 协作

## 1. 背景与问题

公司财务部在 workbuddy 企业版上沉淀 skill，工程化能力薄弱：

1. Skill 输入靠自然语言规则/截图示意，语义不可校验
2. Skill "能改不能微调"，缺少参数化与版本化
3. Skill 可迁移性从未测试，换环境/换模型即失效
4. 违反最小智能分配原则：纯 Python 可做的走了 LLM，workflow 可解的多次调模型
5. 开发即使用，无 A/B 测试、无回归测试
6. 无归因分析与调优闭环

## 2. 目标与非目标

### 2.1 MVP 目标（4-6 周）

构建**评测与回归基线平台**（全栈 Web，内网部署）：

- 导入 workbuddy 导出的 skill 文件，解析为规范化 SkillSpec，版本化落库
- 构建 golden dataset（日志回放种子 + 人工标注 + 边界合成）
- 混合裁判（规则断言为主，LLM judge 兜底）批量评测
- A/B 对照执行：裸模型 vs 带 skill，输出 skill 增益报告
- 版本间回归对比（当前版本 vs 基线版本）
- 完整复现包（配置 + skill 快照 + dataset 快照），一键复跑
- EDD 调优 loop 骨架：失败归因聚类 → 调优建议 → 人工确认 → 新版本自动重跑
- 角色托管：engineer 全包工程操作，reviewer（业务）只判产物正确性

### 2.2 非目标（二期及以后）

- 全自动调优（AI 自动改 prompt 自动重跑）—— MVP 只做半自动 loop
- workflow 类 skill 的平台内重放
- 跨环境/跨模型的可迁移性矩阵测试（数据模型兼容，功能二期）
- 复杂 RBAC 权限体系

## 3. 关键决策（已与需求方确认）

| # | 决策点 | 结论 |
|---|--------|------|
| 1 | MVP 切口 | 评测与回归基线 |
| 2 | workbuddy 集成 | 文件导入（YAML/JSON/Zip） |
| 3 | 评分裁判 | 混合裁判：规则断言为主 + LLM judge 兜底 |
| 4 | 数据集 | 日志回放种子 + 人工标注 + 边界合成补充 |
| 5 | 部署与模型 | 内网部署，模型走企业模型网关 |
| 6 | 交付形态 | 全栈 Web，服务端渲染无前端构建链 |
| 7 | 运行位置 | 双轨制：prompt 类平台内重放；workflow 类导入结果文件 |
| 8 | 架构风格 | 方案 A：模块化单体（分层 router→service→domain→repository→model） |
| 9 | 调优自动化程度 | 半自动：平台出建议与草稿，engineer 确认后落库并自动重跑 |
| 10 | 对照基线 | 必须包含裸模型对照组，证明 skill 有增益 |

## 4. 总体架构

技术栈：Python 3.11+ / FastAPI / Pydantic v2 / SQLAlchemy 2.x（SQLite 起步，可平移 PostgreSQL）/ Jinja2 + HTMX / pytest。

```
Web 层 (HTMX 页面 + REST API)
Router 层 (FastAPI routers)
Service 层   — Skill / Dataset / EvalRun / Report / Tuning 编排
Domain 层    — 评测引擎（纯 Python，不依赖框架，未来可抽包）
               ├ SkillSpec   skill 规范化模型
               ├ Runner      双轨执行器（本地重放 / 外部结果导入 / 裸模型对照）
               ├ Judge       裁判协议 + 规则裁判 + LLM 裁判
               ├ Scorer      聚合评分与回归/A-B 对比
               └ Tuning      归因聚类与调优建议
Repository 层 (SQLAlchemy)
Model 层     (DB schema)
外部依赖：企业模型网关（OpenAI 兼容协议，endpoint 走配置）
```

### 一次评测 Run 的数据流

1. 上传 workbuddy 导出文件 → 解析为 SkillSpec → 落库为不可变版本快照
2. 选择 dataset + 模型配置 + 对照模式（可选裸模型对照组）→ 创建 EvalRun
3. 执行器逐用例执行：
   - prompt 类：变量填充 → 调模型网关 → 收输出
   - workflow 类：生成待执行清单导出 → workbuddy 侧跑 → 结果文件回传合并
   - 对照组（可选）：同一用例裸模型直问
4. 每条输出过裁判器链（规则断言 → LLM judge 兜底，规则全过则短路）→ CaseResult
5. 聚合 → EvalReport（维度分、skill 增益 delta、版本回归 diff、复现包）

执行机制：进程内 asyncio 队列；Run 状态持久化，重启断点恢复；模型网关并发上限 + 指数退避重试。

## 5. 核心域模型

### 5.1 数据库表

| 表 | 关键字段 | 说明 |
|---|---------|------|
| skills | id, name, skill_type, description | skill 主体 |
| skill_versions | id, skill_id, version_tag, source_format, spec_json, created_at | 不可变快照；任何修改 = 新版本 |
| datasets | id, name, description, weights_json | 维度权重等聚合配置 |
| dataset_versions | id, dataset_id, cases_hash, created_at | cases 内容快照，复现可追溯 |
| cases | id, dataset_id, input_text, context_json, expected_output, judge_config_json, source(manual/log_replay/synthetic), priority | 用例 |
| eval_runs | id, skill_version_id, dataset_version_id, model_config_json, control_group(bool), baseline_run_id, status, created_by, created_at | 状态机：pending→running→waiting_external→completed/failed |
| case_results | id, eval_run_id, case_id, actual_output, judge_results_json, score, passed, error, latency_ms, token_usage | 含对照组结果（control 标记） |
| tuning_suggestions | id, eval_run_id, category(prompt/assertion/deterministic), cluster_summary, suggestion_text, draft_spec_json, status(pending/confirmed/rejected), created_at | EDD loop 产物 |
| users | id, name, role(engineer/reviewer) | MVP 简版角色 |

### 5.2 引擎接口（domain 层 Protocol）

```python
class Runner(Protocol):
    def execute(self, spec: SkillSpec | None, case: Case, cfg: ModelConfig) -> CaseExecution: ...

class Judge(Protocol):
    def judge(self, case: Case, exec: CaseExecution) -> JudgeResult: ...

class Scorer(Protocol):
    def aggregate(self, results: list[CaseResult]) -> EvalReport: ...
```

- `Runner` 的 `spec=None` 表示裸模型对照组执行
- JudgeResult 记录断言明细（类型、passed、expected/actual）——归因分析的数据基础

## 6. 裁判器与评分协议

裁判配置挂在用例上（judge_config_json），同 skill 不同用例可考不同维度。

裁判器链（对每条输出按序执行，结果全收集）：

1. **规则裁判（必跑，确定性）**：JSON Schema / 正则 / 数值断言（等于、区间、精度，防小数漂移）/ 关键字包含排除
2. **LLM 裁判（兜底，可配）**：规则盖不住的维度（完整性、表述质量），rubric prompt + JSON 模式输出分数与理由

判定与聚合：

- 单用例 `passed = 规则断言全过 AND judge 分 ≥ 阈值`（阈值 per dataset 可配）
- 维度分：correctness / format / completeness / 自定义维度，权重 per dataset 配置
- A/B 报告：skill 组 vs 对照组逐维度 delta
- 回归对比：当前 run vs baseline_run 逐用例 diff（passed 翻转、分数降幅超阈值 → 回归失败）

judge 成本控制：

- 规则全过短路，不调 LLM
- judge 模型独立可配（便宜模型做裁判）
- judge prompt 强制 JSON 输出；网关异常 → 该用例标 `judge_error`，不静默不阻塞

## 7. 导入导出与双轨执行

### 7.1 SkillSpec 规范化模型

```python
class SkillSpec(BaseModel):
    name: str
    skill_type: Literal["prompt", "workflow"]
    prompt_template: str | None    # prompt 类
    workflow_def: dict | None      # workflow 类（原始结构透传，MVP 不重放）
    variables: list[VariableDef]   # 槽位：名称/类型/必填
    model_defaults: ModelConfig    # 导出时携带的模型参数
```

适配器模式：`SkillImporter` Protocol，`WorkbuddyImporter` 首个实现。映射失败时导入页展示字段级错误明细（字段名、原文、期望值）。

导入流程：上传 → 解析校验（格式/必填/版本号查重）→ 预览页（变量清单、prompt 摘要、workflow 节点数）→ 确认落库为新版本。同名 skill 自动递增版本号，标注与上一版 diff。

### 7.2 双轨执行

- **prompt 类**：变量填充（缺必填变量 → 该用例记 error，不阻塞整轮）→ 调网关 → 收输出
- **workflow 类**：Run 启动生成待执行清单（run_id + case_id + input，CSV/JSON）→ workbuddy 侧批量跑 → 回传结果文件 → 校验 run 标识与 case_id 关联后合并 → 状态从 waiting_external 转 running → 裁判 → 完成

## 8. EDD 调优 Loop（MVP 半自动骨架）

```
评测失败 → 归因聚类 → 调优建议 → engineer 确认 → 新 skill 版本 → 自动重跑 → 新报告
     ↑______________________________________________________________________|
```

- 归因聚类：失败 case 按 JudgeResult 明细聚类（如"数值精度断言挂 8 条，全在千分位"），归因三类：prompt 缺陷 / 断言规则错配 / 该能力应确定性化
- 调优建议：prompt 修改 diff 建议、断言规则修正建议、"该输出应改为 Python checker 校验"的确定性化建议
- 触发方式：run 完成后由 engineer 手动发起归因；当 passed 率低于 dataset 配置阈值时，报告页自动置顶提示"建议发起调优"
- 自动化程度：MVP 半自动——平台生成建议和新版本草稿，engineer 确认后落库并自动触发重跑；不做全自动改 prompt 自跑
- 业务人员（reviewer）全程不接触工程操作，只判产物正确性

## 9. 角色与托管

- engineer：导入 skill、建 dataset、跑评测、确认调优建议——工程操作全包
- reviewer（业务）：标注/确认用例期望输出、验收产物正确性（通过/不通过）
- MVP 实现为用户表 role 字段 + 页面按角色裁剪，不做复杂 RBAC

## 10. 错误处理

遵循全局规范：具体异常、logging、禁裸 except。

- 分层异常：ImportError / ServiceError / DomainError，全局 handler 映射 HTTP 码，页面给可操作提示
- 模型网关：超时/限流/5xx 指数退避重试 3 次，仍失败 → case 标 `gateway_error` 进报告，不静默不阻塞整轮
- 导入：字段级错误明细页；半截失败事务回滚
- 执行器隔离：单条用例异常只记该条 error

## 11. 测试策略

pytest 分层覆盖：

- domain 层纯单元测试为主（Runner/Judge/Scorer 均为 Protocol，mock 便宜）：规则断言矩阵、聚合数学、回归/A-B diff 逻辑、SkillSpec 解析映射
- service 层：内存 SQLite 集成测试
- Web 层：FastAPI TestClient 关键路径（导入→建 run→重放→报告）
- 引擎自证 golden 测试：手工构造"已知答案"的 skill + 用例，引擎跑出的分数必须等于预期值

## 12. 关键假设与风险

| 假设 | 风险 | 缓解 |
|------|------|------|
| workbuddy 历史运行日志可导出 | 日志回放冷启动不可行 | 降级为纯人工标注 + 合成；拿到样本后第一时间验证 |
| workbuddy 导出文件可映射到 SkillSpec | 格式未知，映射可能大面积失败 | 第一周拿真实样本做格式分析；导入页字段级错误明细兜底 |
| 企业模型网关为 OpenAI 兼容协议 | 协议不兼容 | Provider 抽象层，适配器隔离；第一周连通性验证 |
| 内网可装 Python 包 | 依赖审批 | 依赖最小化（FastAPI/SQLAlchemy/Jinja2/HTMX 本地静态），requirements 清单提前给运维 |

## 13. 项目结构（规划）

```
skill-eval-platform/
├─ app/
│  ├─ main.py
│  ├─ config.py
│  ├─ routers/        # Web + API 入口
│  ├─ services/       # 业务编排
│  ├─ domain/         # 评测引擎（纯 Python）
│  │  ├─ spec.py      # SkillSpec
│  │  ├─ runner.py
│  │  ├─ judge.py
│  │  ├─ scorer.py
│  │  └─ tuning.py
│  ├─ repositories/   # SQLAlchemy 数据访问
│  └─ models/         # DB schema
├─ tests/
│  ├─ unit/domain/
│  ├─ integration/services/
│  └─ e2e/
├─ templates/         # Jinja2
├─ static/            # HTMX 等本地静态资源
├─ requirements.txt
└─ docs/superpowers/specs/   # 本文件
```
