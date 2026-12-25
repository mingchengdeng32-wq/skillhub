"""评测执行测试环境：skill v1 + 2 用例数据集 + FakeGateway 伪网关

测试策略（无 pytest-asyncio 依赖的取舍）：
- 单元测试走 EvalService.run_sync(run_id) 同步驱动后台协程，确定性最高；
- 集成测试用 `with TestClient(...)` 让 portal 事件循环跨请求存活，
  后台任务在 POST 与 GET 之间真实执行，再轮询进度片段直至完成。
"""
import pytest

from tests.conftest import FakeGateway
from app.web import db as dbmod
from app.web.deps import Deps
from app.web.repos.dataset_repo import DatasetRepo
from app.web.repos.skill_repo import SkillRepo
from app.web.services.dataset_service import DatasetService
from app.web.services.eval_service import EvalService
from app.web.services.skill_service import SkillService

# workbuddy 导出格式的 prompt skill：必填变量 input_text
SKILL_YAML = """\
name: 报销审核
type: prompt
config:
  prompt: "你是一名财务审核专家。审核：{input_text}。结论必须明确给出驳回或同意。"
  variables:
    - {name: input_text, type: string}
  model: {model: qwen-max}
"""

# 2 条用例：关键字断言 mode=include，伪网关固定返回"审核驳回"时均通过
CASES_YAML = """\
- id: c1
  input_text: 差旅费报销
  context: {input_text: 差旅费报销}
  expected_output: 审核驳回
  judge_config:
    assertions:
      - {type: keyword, keywords: [驳回], mode: include}
- id: c2
  input_text: 办公用品报销
  context: {input_text: 办公用品报销}
  expected_output: 审核驳回
  judge_config:
    assertions:
      - {type: keyword, keywords: [驳回], mode: include}
"""

# 3 条用例：c3 的 context 缺必填变量 input_text → 该条执行出错
CASES_ONE_MISSING_YAML = """\
- id: c1
  input_text: 差旅费报销
  context: {input_text: 差旅费报销}
  expected_output: 审核驳回
  judge_config:
    assertions:
      - {type: keyword, keywords: [驳回], mode: include}
- id: c2
  input_text: 办公用品报销
  context: {input_text: 办公用品报销}
  expected_output: 审核驳回
  judge_config:
    assertions:
      - {type: keyword, keywords: [驳回], mode: include}
- id: c3
  input_text: 招待费报销
  context: {}
  expected_output: 审核驳回
  judge_config:
    assertions:
      - {type: keyword, keywords: [驳回], mode: include}
"""


class EvalEnv:
    """评测测试环境：建好库表/skill/数据集/服务实例与伪网关"""

    def __init__(
        self, tmp_path, cases_yaml: str = CASES_YAML, db_path=None, responder=None
    ) -> None:
        # db_path 可指向应用使用的库文件，使断言连接与路由连接看到同一份数据
        conn = dbmod.connect(db_path or (tmp_path / "eval.db"))
        dbmod.init_schema(conn)
        self.conn = conn
        skill_svc = SkillService(SkillRepo(conn))
        self.skill_version_id = skill_svc.confirm_import(
            skill_svc.preview(SKILL_YAML.encode())
        )
        dataset_repo = DatasetRepo(conn)
        dataset_svc = DatasetService(dataset_repo)
        self.dataset_id = dataset_repo.create_dataset("报销数据集", "")
        result = dataset_svc.import_yaml(self.dataset_id, cases_yaml.encode())
        assert result.errors == [], f"测试用例 YAML 导入失败: {result.errors}"
        self.svc = EvalService(Deps(conn))
        # 伪网关：默认所有调用固定返回"审核驳回"，满足 include 断言
        self.gateway = FakeGateway(responder or (lambda messages, config: "审核驳回"))

    def await_run(self, run_id: int) -> None:
        """测试辅助：同步驱动后台协程跑完整轮（单元测试线程无事件循环）"""
        self.svc.run_sync(run_id)


@pytest.fixture
def eval_env(tmp_path, monkeypatch):
    """造好 skill v1 + 数据集 2 用例 + monkeypatch HttpGateway 为 FakeGateway 的测试环境"""
    env = EvalEnv(tmp_path)
    monkeypatch.setattr(
        "app.web.services.eval_service.HttpGateway", lambda *a, **k: env.gateway
    )
    return env
