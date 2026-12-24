# Phase 2 设计：Web 评测平台（持久化 + 业务自助操作）

日期：2026-12-24
状态：设计定稿（经 4 节逐节确认），待实施计划
前置：Phase 1 领域引擎内核（已合并 PR #1，90 tests）

## 0. 第一约束（不可妥协）

**财务 reviewer（业务人员）的全部操作在浏览器完成，零脚本、零代码、零工程师协助。**
上版教程的复杂度是 Phase 2 要消灭的对象，不是参考。

## 1. 技术栈与运行方式

| 项 | 选择 | 理由 |
|---|---|---|
| Web 框架 | FastAPI | 全局规范指定；分层 router → service → repository |
| 页面渲染 | Jinja2 服务端模板 + HTMX | 无前端构建链，运维 = pip install + uvicorn |
| HTMX 分发 | 本地静态文件（htmx.min.js 入库） | 内网可能无外网，拒绝 CDN 依赖 |
| 数据库 | SQLite（标准库 sqlite3） | 单机小团队；启动自动建表 |
| 异步 | asyncio 进程内后台任务 | 方案 A：单任务运行，第二个 run 提示等待 |
| 密码哈希 | 标准库 hashlib.pbkdf2_hmac | 零新增依赖 |
| Session | itsdangerous 签名 cookie | 仅设置页使用 |

新增依赖（相对 Phase 1 的 pydantic/PyYAML/jsonschema/pytest）：
**fastapi、uvicorn、jinja2、python-multipart、itsdangerous、httpx（测试用）** — 共 6 个，全部主流维护中。

运行：`uvicorn app.main:app --host 0.0.0.0 --port 8000`，浏览器访问。

## 2. 页面与导航（6 页）

顶部导航从左到右 = reviewer 工作顺序：

| # | 页面 | 功能 |
|---|---|---|
| ① | 跑评测（首页） | 选 skill（下拉，显示版本）→ 选数据集 → 点开始 → 同页进度条（"正在评测 12/30…"，2s 轮询）→ 完成后同页报告摘要（总分、通过率、回归结论、对照增益） |
| ② | 报告中心 | 历史 run 列表（时间/skill 版本/数据集/总分/结论标签）。详情页：分维度得分 + 逐用例展开（输入→输出→断言✓✗→裁判理由）+ 复现详情 + 行内标注按钮 |
| ③ | 数据集 | 数据集 CRUD；用例填空式表单（输入文本/期望输出/断言编辑器：下拉选类型→填内容，业务语言）；YAML 整集导入导出 |
| ④ | Skill 库 | 上传 workbuddy 文件 → 解析预览（名称/变量/prompt 摘要）→ 确认入库自动递增版本；两版 diff 视图 |
| ⑤ | 对比分析 | 任选两个历史 run：回归清单（以前过现在挂）+ 分维度增益表，回归条目可跳转报告 |
| ⑥ | 系统设置（唯一密码页） | 网关地址/密钥/默认模型/裁判模型；engineer 专属 |

## 3. 数据模型（8 张表）

```
skills            id · name · baseline_run_id(可空)
skill_versions    id · skill_id · version_no · skill_type · spec_snapshot(json) · created_at
datasets          id · name · description · dimension_weights(json,可空) · created_at
cases             id · dataset_id · case_no · input_text · context(json) ·
                  expected_output(可空) · judge_config(json)
runs              id · skill_version_id · dataset_id · status(queued/running/completed/interrupted)
                  · started_at · finished_at · report(json,可空) · baseline_run_id(本次对比所用)
run_cases         id · run_id · seq · case_snapshot(json) · skill_output · control_output ·
                  usage(json) · skill_judge(json) · control_judge(json) · error(可空)
case_annotations  id · run_case_id · note · created_at · status(pending/adopted/rejected/escalated)
                  · resolution_note(可空)
settings          key · value
```

关键决定：

1. **快照固化**：run 创建时逐条拷贝用例进 run_cases.case_snapshot、skill spec 进 runs 关联的 skill_versions.spec_snapshot。此后改数据集/skill 不影响历史报告可信度。
2. **report json 预计算**：报告页秒开；明细下钻走 run_cases。
3. **基线 = 上次无回归的 run**：评测完成且无回归时更新 skills.baseline_run_id，reviewer 无需理解"基线"概念。

## 4. 评测执行（方案 A）

```
点"开始评测" → 校验（skill 已选/数据集非空/无运行中任务）→ status=queued
→ 快照固化 → status=running
→ asyncio 后台任务逐用例：skill 组渲染prompt→网关→输出；对照组零prompt→输出；
  两组各经 CompositeJudge；每完成一条立即写库（页面进度+1）
→ 单条任何异常记该条 error 继续下一条
→ 全部完成：聚合 EvalReport + 回归对比 + 增益对比 → report 写入 runs → status=completed
→ 无回归则更新基线指针
```

恢复：启动时将 running/queued 标记 interrupted（报告页提示重跑）；网关 30s 超时记该条 gateway_error 继续。

## 5. 错误物化规则（Phase 1 终审 F4 缺口的落地）

reviewer 只见三种用例状态：

| 状态 | 技术来源 | 展示 |
|---|---|---|
| ✅ 通过 | JudgeResult.passed=True | 绿色 |
| ❌ 未通过 | JudgeResult.passed=False（断言不达标/judge_error） | 红色+裁判理由 |
| ⚠️ 执行出错 | CaseExecution.error 非空（missing_variable/gateway_error/unsupported_skill_type） | 黄色+人话原因 |

service 层物化（写死，engineer 契约）：
- 执行层 error → 合成 JudgeResult(passed=False, score=0.0, error=机器可读前缀, dimensions={})
- 裁判层 judge_error → 沿用 Phase 1：passed=False, score=0.0，计分母贡献 0
- 报告归因：⚠️用例单独计数（"N 条执行出错"），**不计入通过率分母**（网关故障不打歪通过率）

## 6. 标注闭环

报告页逐用例行内"输出其实是对的" → 备注框 → case_annotations(pending)
→ 数据集页红色角标"N 条待处理反馈" → 逐条处置：
- 采纳 → 跳转编辑该用例断言/期望值 → adopted
- 拒绝 → 填理由 → rejected
- 转 engineer → escalated

**标注不直接改断言**——反馈先进队列人工确认，防止一键全标导致评测标准漂移（审计要求）。

## 7. 复现包（Phase 1 终审遗留项落地）

run_cases.case_snapshot 固化完整复现上下文：
渲染后 prompt、变量、模型配置（model/temperature/max_tokens）、skill 版本号、网关原始响应（文本/用量/耗时）。
报告页每条用例可展开"复现详情"；engineer 拿 JSON 可逐字节重放。

## 8. 权限

| 操作 | reviewer | engineer |
|---|---|---|
| ①-⑤ 页全部功能 | ✅ | ✅ |
| ⑥ 系统设置 | ❌（密码页，pbkdf2 哈希存 settings） | ✅ |
| 处置标注反馈 | ✅ | ✅ |

## 9. 分期与依赖确认

实施：9 任务两条线（T1-T3 地基 → T4/T5 数据管理并行 → T6 执行 → T7 报告 → T8 对比 → T9 标注），沿用 Phase 1 的 SDD 流程（每任务独立 subagent 审查 + 修复轮 + 全分支终审）。

Phase 3（workflow 外部执行结果回传、golden 数据集日志回放种子）不在本设计内。
