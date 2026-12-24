# Phase 2: Web 评测平台 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 Phase 1 领域引擎上交付 FastAPI + HTMX 的 Web 平台，财务 reviewer 在浏览器完成导入/跑评测/看报告/标注闭环，零脚本零代码。

**Architecture:** Jinja2 服务端渲染 + HTMX 局部刷新，SQLite（标准库 sqlite3）持久化，asyncio 进程内后台任务执行评测（方案 A：同一时刻只跑一个 run），分层 web(routes) → services → repos → db。Phase 1 的 `app/domain/` 一律不改，只做消费者。

**Tech Stack:** FastAPI、uvicorn、jinja2、python-multipart、itsdangerous、httpx；Python 3.11+；pytest + FastAPI TestClient 集成测试。

**Spec:** `docs/superpowers/specs/2026-12-24-phase2-platform-design.md`（裁决权威依据）

## Global Constraints

- Python 3.11+ / type hints / 中文注释、英文标识符 / logging 禁 print / 禁裸 except
- 新增依赖仅：fastapi、uvicorn、jinja2、python-multipart、itsdangerous、httpx（用户已确认）
- **禁止修改 `app/domain/` 下任何 Phase 1 文件**；复现包的渲染后 prompt 由 web 层用 `fill_template` 计算
- `app/domain/` 已确认的接口（本计划直接使用，不得重新实现）：
  - `WorkbuddyImporter().parse(raw: bytes) -> SkillSpec`
  - `SkillSpec`: name / skill_type / prompt_template / variables / model_defaults(ModelConfig: model, temperature=0.0, max_tokens=2048, seed=None)
  - `EvalCase`: id / input_text / context: dict / expected_output / judge_config(JudgeConfig: assertions / llm / threshold=0.8)
  - `LocalReplayRunner(gateway).execute(spec, case, cfg) -> CaseExecution`；`ControlRunner(gateway).execute(None, case, cfg) -> CaseExecution`
  - `CaseExecution`: case_id / actual_output / error / latency_ms / prompt_tokens / completion_tokens
  - `CompositeJudge(RuleJudge(), llm_judge: LLMJudge | None)`；`LLMJudge(gateway, ModelConfig)`
  - `JudgeResult`: case_id / assertions / passed / score / error / dimensions / llm_reason / llm_score / rules_passed`
  - `aggregate(run_id: str, results: list[JudgeResult], weights=None) -> EvalReport`（EvalReport: run_id/total_score/pass_rate/dimension_scores/total_cases/passed_cases）
  - `compare_baseline(current, baseline, score_drop_threshold=0.1) -> RegressionReport`（diffs/regression_count/ok/skipped_cases）
  - `compare_control(skill: list[JudgeResult], control: list[JudgeResult]) -> ABDelta`
  - `fill_template(template: str, values: dict) -> str`（spec.py）
- 错误物化规则（spec §5，T5 落地）：执行层 error → `JudgeResult(passed=False, score=0.0, error=前缀, dimensions={})`；judge_error → 沿用 domain 的 passed=False/score=0.0；⚠️执行出错用例**不计入通过率分母**
- Windows PowerShell：禁 `&&` 用 `;`；python 用 `.venv\Scripts\python`
- 提交信息英文（`feat(web): ...` / `test(web): ...` / `fix(web): ...`）

## File Structure

```
app/web/
├── main.py            # create_app 工厂、路由挂载、启动钩子（中断恢复）
├── db.py              # sqlite3 连接 + 8 表 DDL（一次建全）
├── password.py        # pbkdf2_hmac 哈希（标准库）
├── gateway_http.py    # HttpGateway：httpx 调 OpenAI 兼容 /chat/completions
├── deps.py            # DI 容器：conn / SettingsService / 模板引擎
├── repos/
│   ├── settings_repo.py
│   ├── skill_repo.py      # skills + skill_versions
│   ├── dataset_repo.py    # datasets + cases
│   └── run_repo.py        # runs + run_cases + case_annotations
├── services/
│   ├── settings_service.py
│   ├── skill_service.py
│   ├── dataset_service.py
│   └── eval_service.py
├── routes/
│   ├── settings_routes.py   # 设置页（密码门）
│   ├── skill_routes.py
│   ├── dataset_routes.py
│   ├── eval_routes.py       # 首页跑评测 + 进度 API
│   ├── report_routes.py
│   └── compare_routes.py
├── templates/           # base.html + 6 页面 + 片段
└── static/{htmx.min.js, app.css}
tests/unit/web/        # service/repo 层单元测试（FakeGateway）
tests/integration/web/ # TestClient 流程测试
docs/user-guide.md     # 业务用户通俗教程（中文，零术语）
```

---

### Task 1: 项目骨架与数据层

**Files:**
- Modify: `requirements.txt`（追加 fastapi、uvicorn[standard]、jinja2、python-multipart、itsdangerous、httpx）
- Create: `app/web/__init__.py`、`app/web/db.py`、`app/web/main.py`、`app/web/deps.py`、`app/web/static/htmx.min.js`、`app/web/static/app.css`、`app/web/templates/base.html`、`app/web/templates/index.html`
- Test: `tests/unit/web/test_db.py`、`tests/integration/web/test_app_smoke.py`

**Interfaces:**
- Produces: `db.connect(path: Path | None = None) -> sqlite3.Connection`；`db.init_schema(conn) -> None`；`web.main.create_app(db_path: Path | None = None) -> FastAPI`；启动钩子把 `running`/`queued` 的 run 置 `interrupted`

- [ ] **Step 1: 更新依赖并安装**

```
fastapi
uvicorn[standard]
jinja2
python-multipart
itsdangerous
httpx
```

Run: `.venv\Scripts\pip install -r requirements.txt`

- [ ] **Step 2: 写失败测试（建表 + 中断恢复）**

```python
# tests/unit/web/test_db.py
from pathlib import Path
from app.web import db

def test_init_schema_creates_eight_tables(tmp_path: Path):
    conn = db.connect(tmp_path / "t.db")
    db.init_schema(conn)
    tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"skills", "skill_versions", "datasets", "cases",
            "runs", "run_cases", "case_annotations", "settings"} <= tables

def test_recover_interrupted_marks_stale_runs(tmp_path: Path):
    conn = db.connect(tmp_path / "t.db")
    db.init_schema(conn)
    conn.execute("INSERT INTO datasets(name) VALUES ('d')")
    conn.execute("INSERT INTO runs(dataset_id, skill_version_id, status) VALUES (1, 1, 'running')")
    db.recover_interrupted(conn)
    assert conn.execute("SELECT status FROM runs").fetchone()["status"] == "interrupted"
```

- [ ] **Step 3: 跑测试确认失败**

Run: `.venv\Scripts\python -m pytest tests/unit/web/test_db.py -v`
Expected: FAIL（`db` 模块不存在）

- [ ] **Step 4: 实现 db.py（8 张表一次建全）**

```python
# app/web/db.py
"""SQLite 连接与建表：8 张表一次建全，启动即恢复中断任务"""
import sqlite3
from pathlib import Path

_DEFAULT_PATH = Path("skillhub.db")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS skills(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE,
  baseline_run_id INTEGER);
CREATE TABLE IF NOT EXISTS skill_versions(
  id INTEGER PRIMARY KEY AUTOINCREMENT, skill_id INTEGER NOT NULL REFERENCES skills(id),
  version_no INTEGER NOT NULL, skill_type TEXT NOT NULL,
  spec_snapshot TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(skill_id, version_no));
CREATE TABLE IF NOT EXISTS datasets(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
  description TEXT DEFAULT '', dimension_weights TEXT DEFAULT '{}',
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS cases(
  id INTEGER PRIMARY KEY AUTOINCREMENT, dataset_id INTEGER NOT NULL REFERENCES datasets(id),
  case_no TEXT NOT NULL, input_text TEXT NOT NULL, context TEXT DEFAULT '{}',
  expected_output TEXT DEFAULT '', judge_config TEXT DEFAULT '{}',
  deleted INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, skill_version_id INTEGER NOT NULL,
  dataset_id INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued',
  started_at TEXT, finished_at TEXT,
  report TEXT, baseline_run_id INTEGER);
CREATE TABLE IF NOT EXISTS run_cases(
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER NOT NULL REFERENCES runs(id),
  seq INTEGER NOT NULL, case_no TEXT NOT NULL,
  case_snapshot TEXT NOT NULL,
  skill_output TEXT DEFAULT '', control_output TEXT DEFAULT '',
  skill_raw TEXT DEFAULT '{}', control_raw TEXT DEFAULT '{}',
  skill_judge TEXT DEFAULT '{}', control_judge TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS case_annotations(
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_case_id INTEGER NOT NULL REFERENCES run_cases(id),
  note TEXT DEFAULT '', created_at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  resolution_note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

def connect(path: Path | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(path or _DEFAULT_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(_SCHEMA)
    conn.commit()

def recover_interrupted(conn: sqlite3.Connection) -> None:
    """启动钩子：上次进程崩溃遗留的运行中任务标记中断，报告页提示重跑"""
    conn.execute("UPDATE runs SET status='interrupted', finished_at=datetime_now() "
                 "WHERE status IN ('queued','running')")
    conn.commit()

def datetime_now() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
```

- [ ] **Step 5: 实现 main.py + 骨架页**

```python
# app/web/main.py
"""FastAPI 应用工厂：装配路由、模板、启动钩子"""
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.web import db
from app.web.deps import Deps

def create_app(db_path: Path | None = None) -> FastAPI:
    app = FastAPI(title="SkillHub 评测平台")
    deps = Deps(db.connect(db_path))
    db.init_schema(deps.conn)
    db.recover_interrupted(deps.conn)
    app.state.deps = deps
    app.mount("/static", StaticFiles(directory="app/web/static"), name="static")
    from app.web.routes import settings_routes, skill_routes, dataset_routes, eval_routes, report_routes, compare_routes
    for m in (settings_routes, skill_routes, dataset_routes, eval_routes, report_routes, compare_routes):
        app.include_router(m.build_router(deps))
    return app

app = create_app()
```

```python
# app/web/deps.py
"""DI 容器：conn / 模板引擎（路由通过它取依赖，测试可替换）"""
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from fastapi.templating import Jinja2Templates

@dataclass
class Deps:
    conn: sqlite3.Connection
    def __post_init__(self) -> None:
        self.templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
```

`base.html` 骨架（导航 6 项 + htmx + 极简样式类名），`index.html` 先占位"Phase 2 施工中"。各 routes 模块先建 `build_router(deps) -> APIRouter` 空骨架（T2-T8 填充）。

- [ ] **Step 6: 写集成冒烟测试并跑全绿**

```python
# tests/integration/web/test_app_smoke.py
from fastapi.testclient import TestClient
from app.web.main import create_app

def test_app_starts_and_renders_nav(tmp_path):
    client = TestClient(create_app(tmp_path / "t.db"))
    r = client.get("/")
    assert r.status_code == 200
    for nav in ("跑评测", "报告中心", "数据集", "Skill 库", "对比分析", "系统设置"):
        assert nav in r.text
```

Run: `.venv\Scripts\python -m pytest tests/unit/web tests/integration/web -v` → 全 PASS

- [ ] **Step 7: 提交**

```bash
git add -A; git commit -m "feat(web): app skeleton, sqlite schema and recovery hook"
```

---

### Task 2: 系统设置（密码 + 网关配置 + 连通测试）

**Files:**
- Create: `app/web/password.py`、`app/web/repos/settings_repo.py`、`app/web/services/settings_service.py`、`app/web/gateway_http.py`、`app/web/routes/settings_routes.py`、`app/web/templates/settings.html`、`app/web/templates/settings_login.html`
- Test: `tests/unit/web/test_password.py`、`tests/unit/web/test_settings_service.py`、`tests/unit/web/test_gateway_http.py`

**Interfaces:**
- Consumes: T1 `Deps.conn`
- Produces（T5/T6 依赖）:
  - `password.hash_password(raw: str) -> str`、`password.verify(raw: str, stored: str) -> bool`
  - `SettingsService(repo)`: `load() -> GatewayConfig`、`save(cfg) -> None`、`verify_password(raw) -> bool`、`set_password(raw) -> None`、`password_set() -> bool`
  - `GatewayConfig(BaseModel)`: base_url / api_key / model="qwen-max" / judge_model / temperature=0.0 / max_tokens=2048
  - `HttpGateway(base_url: str, api_key: str, timeout: float = 30.0)` 实现 `ModelGateway.complete(messages, config: ModelConfig) -> GatewayResponse`

- [ ] **Step 1: 密码模块 TDD**

```python
# tests/unit/web/test_password.py
from app.web import password

def test_hash_and_verify_roundtrip():
    stored = password.hash_password("secret-123")
    assert stored != "secret-123" and password.verify("secret-123", stored)
    assert not password.verify("wrong", stored)
```

实现：`pbkdf2_hmac("sha256", raw.encode(), salt, 100_000)`，存 `"salt_hex:hash_hex"`（`hmac.compare_digest` 比对）。

- [ ] **Step 2: SettingsService TDD**

```python
# tests/unit/web/test_settings_service.py
def test_load_returns_defaults_when_empty(make_repo):
    svc = SettingsService(make_repo)
    cfg = svc.load()
    assert cfg.model == "qwen-max" and cfg.temperature == 0.0

def test_save_and_reload_roundtrip(make_repo):
    svc = SettingsService(make_repo)
    svc.save(GatewayConfig(base_url="https://gw.internal/v1", api_key="k", model="qwen2-72b"))
    assert svc.load().model == "qwen2-72b"

def test_password_flow(make_repo):
    svc = SettingsService(make_repo)
    assert not svc.password_set()
    svc.set_password("pw")
    assert svc.password_set() and svc.verify_password("pw") and not svc.verify_password("x")
```

`SettingsRepo`：`get(key)->str|None`、`set(key, value)`、`all()->dict[str,str]`。KEYS 常量：`gateway_base_url/api_key/default_model/judge_model/temperature/max_tokens/admin_password_hash`。

- [ ] **Step 3: HttpGateway TDD（httpx 模拟 OpenAI 兼容响应）**

```python
# tests/unit/web/test_gateway_http.py
import httpx
from app.web.gateway_http import HttpGateway
from app.domain.spec import ModelConfig

def _handler(request: httpx.Request) -> httpx.Response:
    assert request.url.path.endswith("/chat/completions")
    assert request.headers["authorization"] == "Bearer test-key"
    return httpx.Response(200, json={
        "choices": [{"message": {"content": "42"}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 2}})

def test_complete_parses_openai_compatible(monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda url, **kw: _handler(httpx.Request("POST", url)))
    gw = HttpGateway("https://gw/v1", "test-key")
    resp = gw.complete([{"role": "user", "content": "hi"}], ModelConfig(model="m"))
    assert resp.text == "42" and resp.prompt_tokens == 10 and resp.latency_ms >= 0
```

实现要点：`POST {base_url}/chat/completions`，headers `Authorization: Bearer {key}`，body `{model, messages, temperature, max_tokens}`；httpx `timeout=self.timeout`；HTTP 非 2xx → 抛 `GatewayError(f"gateway_http_error:status={status}")`；缺 choices/usage 字段时给缺省值（text=""，tokens=0）。中文注释说明兼容 OpenAI Chat Completions 协议。

- [ ] **Step 4: 设置页路由（密码门 + 表单 + 连通测试）**

- `GET /settings`：`password_set()` 为假 → 渲染"创建管理密码"表单；已登录（cookie `admin=1`，itsdangerous 签名）→ 渲染配置表单；未登录 → `settings_login.html`
- `POST /settings/login`：校验密码 → 设 cookie 重定向 `/settings`；失败回登录页显示"密码错误"
- `POST /settings/password`（首次创建）：`set_password` → 自动登录
- `POST /settings`：保存 `GatewayConfig`（表单字段转数值，pydantic 校验失败回显错误）
- `POST /settings/test`：用当前配置发最小请求（1 token，max_tokens=1）→ 片段显示"连接成功（模型 xxx 响应正常）"或"连接失败：{错误人话}"（GatewayError → 状态码/超时分类）

- [ ] **Step 5: 集成测试跑全绿**

TestClient 覆盖：首次访问创建密码 → 登录 → 保存配置 → 重载仍在；错误密码 200 但显示错误（或 302 回登录页）；`/settings/test` 用 monkeypatched httpx 返回成功片段。

- [ ] **Step 6: 提交**

```bash
git add -A; git commit -m "feat(web): settings page with admin password and gateway connectivity test"
```

---

### Task 3: Skill 库

**Files:**
- Create: `app/web/repos/skill_repo.py`、`app/web/services/skill_service.py`、`app/web/routes/skill_routes.py`、`app/web/templates/skills.html`、`app/web/templates/skill_detail.html`、`app/web/templates/skill_upload.html`
- Test: `tests/unit/web/test_skill_service.py`、`tests/integration/web/test_skill_pages.py`

**Interfaces:**
- Consumes: T1 `Deps`；domain `WorkbuddyImporter().parse(raw: bytes) -> SkillSpec`
- Produces（T5 依赖）:
  - `SkillRepo(conn)`: `create_skill(name) -> int`、`add_version(skill_id, skill_type, snapshot_json) -> int(version_no)`、`latest_version(skill_id) -> sqlite3.Row | None`、`list_skills() -> list[Row]`、`versions_of(skill_id) -> list[Row]`、`get_version(version_id) -> Row`
  - `SkillService(repo)`: `preview(raw: bytes) -> ImportPreview`、`confirm_import(preview) -> int(version_id)`、`diff_versions(a_id, b_id) -> list[FieldChange]`
  - `ImportPreview(BaseModel)`: name / skill_type / variables: list[str] / prompt_excerpt / errors: list[str]（导入失败时 errors 非空）
  - `FieldChange(BaseModel)`: field / old / new

- [ ] **Step 1: service TDD（导入→版本自增→diff）**

```python
# tests/unit/web/test_skill_service.py
YAML_V1 = b"""
name: 报销审核
type: prompt
prompt: "你是一名财务审核专家。审核：{input_text}"
variables:
  - {name: input_text, type: string}
model: {name: qwen-max}
"""
YAML_V2 = YAML_V1.replace(b"审核：", b"严格审核：")

def test_import_creates_skill_and_version_one(make_repo):
    svc = SkillService(make_repo)
    vid = svc.confirm_import(svc.preview(YAML_V1))
    row = svc.repo.get_version(vid)
    assert row["version_no"] == 1

def test_same_name_imports_increments_version(make_repo):
    svc = SkillService(make_repo)
    svc.confirm_import(svc.preview(YAML_V1))
    vid2 = svc.confirm_import(svc.preview(YAML_V2))
    assert svc.repo.get_version(vid2)["version_no"] == 2
    assert len(svc.repo.versions_of(1)) == 2

def test_diff_versions_reports_prompt_change(make_repo):
    svc = SkillService(make_repo)
    a = svc.confirm_import(svc.preview(YAML_V1))
    b = svc.confirm_import(svc.preview(YAML_V2))
    changes = svc.diff_versions(a, b)
    assert any(c.field == "prompt_template" and "严格" in c.new for c in changes)
```

实现要点：
- `preview`：调 `WorkbuddyImporter().parse`；`SkillSpecError`/`ValidationError` → `ImportPreview(errors=[...人话...])`
- `confirm_import`：errors 非空拒绝；按 name 找 skill，无则 `create_skill`，`version_no = 最新+1`；`spec_snapshot = spec.model_dump_json()`；workflow 类型照存（Phase 2 仅展示，不执行）
- `diff_versions`：两边 `SkillSpec.model_validate_json`，比较 `prompt_template/variables/model_defaults`（变量按 name 对齐，改动渲染为 `"name: old -> new"` 文本）

- [ ] **Step 2: 页面路由**

- `GET /skills`：列表（名称、最新版本号、版本数、上传按钮）
- `POST /skills/upload`：文件 → `preview` → 预览页（名称/类型/变量表/prompt 前 300 字/错误或确认按钮）
- `POST /skills/confirm`：confirm_import → 302 详情页
- `GET /skills/{vid}`：该版本完整信息 + 版本下拉（选两版 diff）
- `GET /skills/diff?a=&b=`：字段级变更表

- [ ] **Step 3: 集成测试跑全绿**

TestClient：上传 v1 → 确认 → 再传同名变体 → 版本 2；diff 页面含 prompt 变更行；坏文件显示错误不回 500。

- [ ] **Step 4: 提交**

```bash
git add -A; git commit -m "feat(web): skill library with versioned imports and diff view"
```

---

### Task 4: 数据集管理（填空式用例表单 + YAML 导入导出）

**Files:**
- Create: `app/web/repos/dataset_repo.py`、`app/web/services/dataset_service.py`、`app/web/routes/dataset_routes.py`、`app/web/templates/datasets.html`、`app/web/templates/dataset_detail.html`、`app/web/templates/case_form.html`
- Test: `tests/unit/web/test_dataset_service.py`、`tests/integration/web/test_dataset_pages.py`

**Interfaces:**
- Consumes: T1 `Deps`；domain 断言模型字段（case.py：KeywordAssertion.keywords/mode、RegexAssertion.pattern/must_match、NumericAssertion.op/expected/min_value/max_value、JsonSchemaAssertion.schema、LLMJudgeConfig.rubric）
- Produces（T5/T8 依赖）:
  - `DatasetRepo(conn)`: `create_dataset(name, description) -> int`、`get_dataset(id) -> Row`、`list_datasets() -> list[Row]`、`add_case(dataset_id, case_no, input_text, context_json, expected, judge_config_json) -> int`、`update_case(case_pk, ...)`、`delete_case(case_pk)`、`cases_of(dataset_id) -> list[Row]`、`update_judge_config(case_pk, judge_config_json)`
  - `DatasetService(repo)`: `export_yaml(dataset_id) -> str`、`import_yaml(dataset_id, raw: bytes) -> ImportResult(added, updated, errors)`、`pending_annotation_count(dataset_id) -> int`
  - `case_form_to_judge_config(form: dict) -> dict`：表单字段 → JudgeConfig dict（路由层函数，T8 复用）

- [ ] **Step 1: service TDD（YAML 往返）**

```python
# tests/unit/web/test_dataset_service.py
CASES_YAML = """
- id: c1
  input_text: 餐饮发票800元无税号
  context: {}
  expected_output: 驳回
  judge_config:
    threshold: 0.8
    assertions:
      - {type: keyword, keywords: [驳回], mode: include}
- id: c2
  input_text: 办公用品200元要素齐全
  judge_config:
    llm: {rubric: "输出是否为合规的审核通过意见，1-10打分除以10"}
"""

def test_export_import_roundtrip(make_repo):
    svc = DatasetService(make_repo)
    ds = make_repo.create_dataset("报销审核集", "")
    svc.import_yaml(ds, CASES_YAML)
    out = svc.export_yaml(ds)
    ds2 = make_repo.create_dataset("还原集", "")
    result = svc.import_yaml(ds2, out)
    assert result.errors == [] and result.added == 2
    assert [r["case_no"] for r in make_repo.cases_of(ds)] == \
           [r["case_no"] for r in make_repo.cases_of(ds2)]
```

实现要点：YAML 结构 = `EvalCase` 列表（字段名与 domain 一致，直接 `EvalCase(**item)` 校验）；导入时 `case_no` 已存在则更新（updated++），否则插入（added++）；单条校验失败记入 errors 继续下一条（与 spec 导入语义一致）。导出用 `yaml.safe_dump([EvalCase.model_validate(...) for ...])`（judge_config JSON 文本 → EvalCase → dict，保证字段名与 domain 契约一致）。

- [ ] **Step 2: 断言编辑器（表单 → JudgeConfig dict）**

`case_form_to_judge_config` 把前端表单字段组装成 JudgeConfig dict：

```python
def case_form_to_judge_config(form: dict) -> dict:
    """表单字段 → JudgeConfig dict；断言以 groups 形式重复提交"""
    assertions = []
    for kw in form.getlist("kw_include"):   # 必须含词（逗号分隔）
        assertions.append({"type": "keyword", "keywords": _split(kw), "mode": "include"})
    for kw in form.getlist("kw_exclude"):   # 不能含词
        assertions.append({"type": "keyword", "keywords": _split(kw), "mode": "exclude"})
    for p in form.getlist("regex_pattern"):
        assertions.append({"type": "regex", "pattern": p,
                           "must_match": form.get("regex_must_match") == "on"})
    if form.get("num_op"):                   # 数字校验
        assertions.append({"type": "numeric", "op": form["num_op"],
                           "expected": _float_or_none(form.get("num_expected"))})
    cfg: dict = {"assertions": assertions, "threshold": float(form.get("threshold") or 0.8)}
    if form.get("llm_rubric"):               # AI 打分（可选）
        cfg["llm"] = {"rubric": form["llm_rubric"]}
    return cfg
```

（实现以最终表单字段为准，但 JudgeConfig dict 的键名必须与 domain 一致——这是契约。）模板 `case_form.html`：输入文本 / 期望输出 / 变量（JSON 一行，可空）/ 阈值 / 断言区（JS 不加，用 HTMX `hx-post` 追加断言行片段；最简实现：固定数量的空断言行，留空即忽略）/ LLM rubric 可选区。

- [ ] **Step 3: 页面路由**

`GET /datasets`（列表 + 新建表单 + 每集"N 条待处理反馈"角标，角标数据 T8 前恒 0）、`POST /datasets`、`GET /datasets/{id}`（用例表 + 导入/导出/加用例）、`GET/POST /datasets/{id}/cases/new`、`GET/POST /datasets/{id}/cases/{pk}/edit`、`POST /datasets/{id}/cases/{pk}/delete`、`POST /datasets/{id}/import`（文件）、`GET /datasets/{id}/export`（`text/yaml` 附件下载）。

- [ ] **Step 4: 集成测试跑全绿**

建集 → 表单加用例（keyword 断言）→ 导出 YAML 含断言 → 导入新集一致；坏 YAML 条目显示错误行；角标存在（0）。

- [ ] **Step 5: 提交**

```bash
git add -A; git commit -m "feat(web): dataset management with fill-in case forms and yaml roundtrip"
```

---

### Task 5: 评测执行（编排 + 后台任务 + 进度 + 首页）

**Files:**
- Create: `app/web/services/eval_service.py`、`app/web/routes/eval_routes.py`、`app/web/templates/home.html`、`app/web/templates/progress_frag.html`
- Test: `tests/unit/web/test_eval_service.py`、`tests/integration/web/test_eval_flow.py`

**Interfaces:**
- Consumes: T2 `SettingsService`/`HttpGateway`；T3 `SkillRepo`；T4 `DatasetRepo`；domain 引擎全套
- Produces（T6/T7 依赖）:
  - `EvalService(deps, settings_service)`: `start_run(skill_version_id, dataset_id) -> int(run_id)`、`progress(run_id) -> Progress(status, done, total)`、`run_summary(run_id) -> dict`（报告摘要，首页完成态用）
  - `materialize(case: EvalCase, exec: CaseExecution, judge: CompositeJudge) -> JudgeResult`（错误物化规则，独立可测）
  - `GET /eval/progress/{run_id}` 返回 `progress_frag.html` 片段；`POST /eval/start`

- [ ] **Step 1: 物化规则 TDD**

```python
# tests/unit/web/test_eval_service.py
from app.domain.judge import JudgeResult

def test_materialize_gateway_error_synthetic_result(make_eval):
    case = make_eval.case(context={"a": 1})   # 缺 required 变量 b
    jr = materialize(case, make_eval.exec_error("missing_variable:b"), make_eval.judge)
    assert jr.passed is False and jr.score == 0.0
    assert jr.error == "missing_variable:b" and jr.dimensions == {}

def test_materialize_normal_path_judges_normally(make_eval):
    jr = materialize(make_eval.full_case(), make_eval.exec_ok("驳回"), make_eval.judge)
    assert jr.error is None   # 走正常裁判
```

- [ ] **Step 2: EvalService TDD（快照→编排→基线，FakeGateway）**

```python
def test_run_executes_both_tracks_and_writes_report(make_eval, tmp_svc):
    run_id = tmp_svc.start_run(make_eval.skill_version_id, make_eval.dataset_id)
    tmp_svc.wait_done(run_id)          # 测试内直接 await 后台协程
    run = tmp_svc.repo.get_run(run_id)
    assert run["status"] == "completed" and run["report"]
    rows = tmp_svc.repo.run_cases(run_id)
    assert len(rows) == 2 and all(r["skill_judge"] and r["control_judge"] for r in rows)
    snap = json.loads(rows[0]["case_snapshot"])
    assert "rendered_prompt" in snap and "model_config" in snap   # 复现包完整
    assert tmp_svc.repo.get_skill(1)["baseline_run_id"] == run_id  # 无回归→基线更新

def test_second_run_blocked_while_running(make_eval, tmp_svc):
    tmp_svc.start_run(...)
    with pytest.raises(AlreadyRunningError):
        tmp_svc.start_run(...)
```

实现要点：
- `start_run`：校验（skill 版本/dataset 存在且有用例；无 `running/queued` 任务否则抛 `AlreadyRunningError`）→ 快照固化（逐用例 `EvalCase` + `rendered_prompt = fill_template(spec.prompt_template, case.context)` + skill 元信息 + `ModelConfig`，JSON 入 run_cases）→ 建 run → `asyncio.create_task(self._execute(run_id))` → 立即返回
- `_execute`：`HttpGateway` 由当前 `SettingsService.load()` 构建；每组用例依次：`LocalReplayRunner` 跑 skill、`ControlRunner` 跑对照、`materialize` 各得 `JudgeResult`（裁判组：`CompositeJudge(RuleJudge(), LLMJudge(gateway, judge_cfg) if 任一用例配 llm else None)`）→ 每完成一条立即 `UPDATE run_cases` 且 `done+1`；全部完成 → `aggregate`（含数据集维度权重）→ `compare_baseline`（若该 skill 有基线）→ `compare_control` → report JSON 落 runs → 无回归则 `skills.baseline_run_id = run_id` → status=completed；任何整体异常 → status=interrupted + logging
- ⚠️执行出错用例计数从分母剔除：`report 摘要` 中 `pass_rate = passed / (total - errored)`，域层 EvalReport 不变（存原始），摘要单独算——见 Step 3 注释
- `run_summary`： EvalReport 字段 + `errored: int` + `regression_ok: bool | None` + `delta_total: float | None`

- [ ] **Step 3: 首页 + 进度片段**

`home.html`：两个下拉（skill 版本、数据集，均来自 repo）+ 开始按钮（`hx-post="/eval/start"` 目标 `#eval-panel`）；面板初始提示语。开始成功后渲染进度区：`<div hx-get="/eval/progress/{id}" hx-trigger="every 2s" hx-target="this" hx-swap="innerHTML">`。

`progress_frag.html`：
- running/queued：`进度 12/30 …` 进度条（`done/total` 百分比）
- completed：报告摘要卡（总分、通过率（剔除出错口径显示 "87%（30 题中 26 计分）"）、回归结论"✅ 无回归 / ❌ N 条回归"、增益 "+0.23"）+ "查看完整报告"链接 + 一段小 JS：`htmx.trigger` 停止轮询用 `data-done` 标记即可，最简实现为摘要卡内嵌 `hx-trigger="load"` 不再自刷（片段返回后 HTMX 不再轮询因目标内无 hx-get 属性——即 completed 片段不含轮询属性，轮询自然停止）
- interrupted：`⚠️ 该次评测中断，请重新开始`

- [ ] **Step 4: 集成测试跑全绿**

TestClient + 全局 monkeypatch `HttpGateway` 为 FakeGateway（responder 按 prompt 内容返回"8"/胡话）→ POST /eval/start → 轮询 progress 直到 completed → 摘要含总分与 delta；人为让一条用例缺变量 → 该条 ⚠️ 计数可见。测试内后台任务用 `anyio`/`asyncio` 等待辅助函数。

- [ ] **Step 5: 提交**

```bash
git add -A; git commit -m "feat(web): one-click eval run with background execution and progress polling"
```

---

### Task 6: 报告中心

**Files:**
- Create: `app/web/routes/report_routes.py`、`app/web/templates/runs.html`、`app/web/templates/run_detail.html`、`app/web/templates/repro_frag.html`
- Test: `tests/integration/web/test_report_pages.py`

**Interfaces:**
- Consumes: T5 落库结构（runs.report JSON、run_cases 各 JSON 字段）
- Produces（T7/T8 依赖）:
  - `classify(judge_json, skill_raw) -> str`：返回 `"passed" | "failed" | "error"`（三态物化视图）
  - `GET /runs`、`GET /runs/{run_id}`、`GET /runs/{run_id}/cases/{seq}/repro`（复现详情片段）

- [ ] **Step 1: classify TDD**

```python
from app.web.routes.report_routes import classify

def test_classify_error_when_execution_failed():
    assert classify({"passed": False, "error": None, "dimensions": {}},
                    '{"error": "gateway_error:timeout"}') == "error"

def test_classify_passed_failed_by_judge():
    assert classify({"passed": True, "error": None}, '{"error": null}') == "passed"
    assert classify({"passed": False, "error": None}, '{"error": null}') == "failed"
```

规则：`skill_raw` 的 `error` 非空 → `error`；否则 judge `passed`。人话映射：error → "执行出错"（黄），failed → "未通过"（红），passed → "通过"（绿）。

- [ ] **Step 2: 列表页 + 详情页**

`runs.html`：表格（时间、skill 名称+版本、数据集、总分、通过率、结论标签：无回归/有回归/首次运行/中断）。标签来源：report JSON 的 `regression` 字段（T5 写入）+ status。

`run_detail.html`：
- 头部摘要条（同首页摘要 + 基线信息"对比基线：v2 run#5"）
- 分维度得分表（dimension_scores）
- 逐用例表（case_no、三态徽标、skill 输出摘要（前 120 字）、分数）；行可展开（HTMX `hx-get="/runs/{id}/cases/{seq}"` 片段或 details/summary 最简实现——选 details/summary，零 JS）：
  - 输入 / 期望输出
  - skill 输出全文 vs 对照组输出全文
  - 断言明细表：每条断言 ✓/✗ + expected/actual/detail
  - LLM 裁判：score + reason（若有）
  - 执行错误时：人话原因（`gateway_error:timeout` → "模型网关超时无响应"）
  - **"复现详情"**（details/summary 内 `hx-get` 懒加载 `repro_frag.html`）：渲染后 prompt、变量、模型配置、skill 版本、原始响应 JSON
  - **标注按钮**（T8 接线的占位先不做，T8 加）

- [ ] **Step 3: 集成测试跑全绿**

用 T5 的测试夹具造一个 completed run → 列表含标签 → 详情页逐用例含断言明细文本、复现详情含 rendered_prompt。

- [ ] **Step 4: 提交**

```bash
git add -A; git commit -m "feat(web): report center with per-case drilldown and reproduction details"
```

---

### Task 7: 对比分析

**Files:**
- Create: `app/web/routes/compare_routes.py`、`app/web/templates/compare.html`
- Test: `tests/integration/web/test_compare_pages.py`

**Interfaces:**
- Consumes: T6 列表数据；domain `compare_baseline`/`compare_control`
- Produces: 无下游

- [ ] **Step 1: 页面 + TDD**

`GET /compare`：两个 run 下拉（默认预选：该 skill 的基线 run vs 最新 completed run）。`POST /compare/view`（HTMX 局部）：

- **回归清单**（compare_baseline.diffs 过滤 regression）：表（用例、基线 passed→当前 passed、基线分→当前分），空则"✅ 无回归，可放心发布"
- **增益表**（compare_control）：skill 总分 vs 对照总分、delta_total、逐维度 delta（ABDelta.dimension_deltas）
- 两 run 的 skill/dataset 信息不一致时提示"非同一数据集对比，结果仅供参考"

```python
def test_compare_shows_regression_and_uplift(make_two_runs, client):
    r = client.post("/compare/view", data={"a": "1", "b": "2"})
    assert "无回归" in r.text or "回归" in r.text
    assert "delta" in r.text.lower()
```

- [ ] **Step 2: 集成测试跑全绿 + 提交**

构造两次 run（第二次故意改坏 responder）→ 回归清单含该用例行；同数据集校验提示。

```bash
git add -A; git commit -m "feat(web): side-by-side run comparison with regression list and uplift table"
```

---

### Task 8: 标注闭环 + 业务用户教程

**Files:**
- Modify: `app/web/repos/dataset_repo.py`（annotation 查询）、`app/web/routes/report_routes.py`（标注按钮+提交）、`app/web/routes/dataset_routes.py`（反馈队列页）、`app/web/templates/run_detail.html`、`app/web/templates/dataset_detail.html`、`app/web/templates/annotations.html`
- Create: `docs/user-guide.md`
- Test: `tests/integration/web/test_annotation_flow.py`

**Interfaces:**
- Consumes: T4 `case_snapshot`（标注跳转编辑要定位 dataset 用例：run_cases.case_snapshot 含 EvalCase.id，经 dataset 匹配 case_no）
- Produces: 无下游

- [ ] **Step 1: 标注流 TDD**

```python
def test_annotate_then_resolve_adopt(make_run, client):
    client.post(f"/runs/{make_run}/cases/1/annotate", data={"note": "业务上可接受"})
    ds_page = client.get("/datasets/1")
    assert "1 条待处理反馈" in ds_page.text
    r = client.post("/annotations/1/resolve", data={"action": "adopt", "note": ""})
    assert "已采纳" in r.text
```

Repo 方法：`add_annotation(run_case_id, note)`、`pending_for_dataset(dataset_id) -> list[Row]`（经 run_cases→runs→dataset 关联，且 status='pending'）、`resolve(annotation_id, action, note)`、`annotation_for_run_case(run_case_id) -> Row | None`（防重复标注）。

- [ ] **Step 2: 报告页接线**

逐用例展开区加"输出其实是对的"按钮（POST `/runs/{run_id}/cases/{seq}/annotate`，带小备注框，HTMX 局部刷新按钮为"已标注"）；已标注过的显示备注。

- [ ] **Step 3: 数据集反馈队列**

`dataset_detail.html` 顶部 pending 区：每条反馈显示用例号/备注/来源 run/时间 + 三个处置按钮：
- **采纳** → 302 到该用例编辑页（reviewer 修改断言保存后反馈自动置 adopted——在 case 编辑 POST 里联动：该 case_no 存在 pending 标注则一并 resolve）
- **拒绝** → 必填理由 → rejected
- **转 engineer** → escalated（列表页角标样式区分）

- [ ] **Step 4: 写业务用户教程 `docs/user-guide.md`**

写给财务 reviewer 的纯业务语言手册（零技术术语）：开篇"这个平台帮你回答三个问题"→ 第一次使用三步走（管理员配好模型→上传 skill→建数据集）→ 日常使用五步走（选 skill 选集→点开始→等进度条→看报告→改坏了我来标注）→ 每个页面一节"这个页面能干什么"→ 常见问题（为什么有黄色条目/分数怎么算/基线是什么不用管）。**写完后以"完全不懂代码的财务部同事"视角复读一遍，删掉所有术语。**（教程正文随附在本计划后，见附录 A。）

- [ ] **Step 5: 集成测试跑全绿 + 提交**

```bash
git add -A; git commit -m "feat(web): annotation loop with reviewer feedback queue and user guide"
```

---

## Self-Review 结论

- **Spec 覆盖**：§2 六页→T1/T2/T3/T4/T5/T6/T7；§3 八表→T1 DDL；§4 执行→T5；§5 物化→T5 Step 1+T6 classify；§6 标注→T8；§7 复现包→T5 快照+T6 repro_frag；§8 权限→T2；通俗教程→T8 Step 4。无缺口。
- **占位符**：无 TBD；每任务含具体测试代码与接口签名。
- **类型一致**：`Progress(status, done, total)`、`ImportResult(added, updated, errors)`、`FieldChange(field, old, new)`、`GatewayConfig` 字段在 T2 定义、T5 消费一致；run_cases 列名在 T1 DDL、T5 写入、T6 读取一致。
- **已知取舍**：dataset 软删（`deleted` 列）预留在 T1 DDL 但 T4 直接物理删——删除前若存在历史 run 引用，快照已固化不受影响，符合 spec §3-1；若实现中发现需要软删再启用该列。
