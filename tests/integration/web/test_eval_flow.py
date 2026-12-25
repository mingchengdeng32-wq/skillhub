"""评测流程集成测试：TestClient 全链路（发起 → 轮询进度 → 完成摘要）

用 `with TestClient(...)` 让 anyio portal 事件循环跨请求存活，
这样 POST 里 create_task 的后台协程在响应返回后仍能被执行。
"""
import time

from fastapi.testclient import TestClient

from app.web.main import create_app
from tests.unit.web.conftest import CASES_ONE_MISSING_YAML, CASES_YAML, EvalEnv


def _client_with_env(tmp_path, monkeypatch, cases_yaml=None, responder=None) -> tuple[TestClient, EvalEnv]:
    """共享同一 db 文件的应用客户端 + 预置好 skill/数据集的测试环境"""
    db_path = tmp_path / "app.db"
    client = TestClient(create_app(db_path))
    env = EvalEnv(
        tmp_path,
        cases_yaml=cases_yaml or CASES_YAML,
        db_path=db_path,
        responder=responder,
    )
    monkeypatch.setattr(
        "app.web.services.eval_service.HttpGateway", lambda *a, **k: env.gateway
    )
    return client, env


def _wait_fragment(client: TestClient, run_id: int, needle: str, timeout: float = 5.0) -> str:
    """轮询进度片段直到出现目标文案（后台任务在 portal 循环中异步执行）"""
    deadline = time.monotonic() + timeout
    text = ""
    while time.monotonic() < deadline:
        text = client.get(f"/eval/progress/{run_id}").text
        if needle in text:
            return text
        time.sleep(0.05)
    raise AssertionError(f"等待 {needle!r} 超时，最后片段: {text!r}")


def test_home_page_renders_selects(tmp_path, monkeypatch):
    client, _ = _client_with_env(tmp_path, monkeypatch)
    r = client.get("/")
    assert r.status_code == 200
    assert "报销审核" in r.text and "报销数据集" in r.text
    assert "/eval/start" in r.text


def test_eval_flow_progress_and_summary(tmp_path, monkeypatch):
    client, env = _client_with_env(tmp_path, monkeypatch)
    with client:
        r = client.post(
            "/eval/start",
            data={"skill_version_id": env.skill_version_id, "dataset_id": env.dataset_id},
        )
        assert r.status_code == 200
        assert 'hx-get="/eval/progress/' in r.text
        run_id = int(r.text.split('/eval/progress/')[1].split('"')[0])
        # 轮询到进度 2/2，随后片段含完成摘要与报告链接
        text = _wait_fragment(client, run_id, "2/2")
        text = _wait_fragment(client, run_id, "查看完整报告")
        assert "总分" in text and "通过率" in text
        # 完成的片段不再自带轮询属性
        assert "every 2s" not in text


def test_eval_flow_errored_case_shown_in_summary(tmp_path, monkeypatch):
    client, env = _client_with_env(tmp_path, monkeypatch, cases_yaml=CASES_ONE_MISSING_YAML)
    with client:
        r = client.post(
            "/eval/start",
            data={"skill_version_id": env.skill_version_id, "dataset_id": env.dataset_id},
        )
        run_id = int(r.text.split('/eval/progress/')[1].split('"')[0])
        text = _wait_fragment(client, run_id, "查看完整报告")
        assert "出错 1 条" in text


def test_second_start_blocked_while_running(tmp_path, monkeypatch):
    # 慢响应伪网关：保证第二次 POST 到来时首跑仍在执行（瞬时网关会先完成）
    def slow_responder(messages, config):
        time.sleep(0.2)
        return "审核驳回"

    client, env = _client_with_env(tmp_path, monkeypatch, responder=slow_responder)
    with client:
        r1 = client.post(
            "/eval/start",
            data={"skill_version_id": env.skill_version_id, "dataset_id": env.dataset_id},
        )
        assert r1.status_code == 200
        r2 = client.post(
            "/eval/start",
            data={"skill_version_id": env.skill_version_id, "dataset_id": env.dataset_id},
        )
        assert r2.status_code == 200
        assert "运行中" in r2.text


def test_start_validation_error_renders_fragment(tmp_path, monkeypatch):
    client, env = _client_with_env(tmp_path, monkeypatch)
    with client:
        r = client.post(
            "/eval/start",
            data={"skill_version_id": env.skill_version_id, "dataset_id": 9999},
        )
        assert r.status_code == 200
        assert "不存在" in r.text or "not found" in r.text


def test_start_empty_selection_renders_hint_fragment(tmp_path, monkeypatch):
    """空库下拉框提交空值：不得 422 裸 JSON，渲染错误片段并提示先选择"""
    client, _ = _client_with_env(tmp_path, monkeypatch)
    with client:
        r = client.post(
            "/eval/start",
            data={"skill_version_id": "", "dataset_id": ""},
        )
        assert r.status_code == 200
        assert "请先选择 skill 和数据集" in r.text


def test_progress_of_interrupted_run(tmp_path, monkeypatch):
    client, env = _client_with_env(tmp_path, monkeypatch)
    run_id = env.svc.repo.create_run(env.skill_version_id, env.dataset_id, None)
    env.svc.repo.interrupt_run(run_id)
    with client:
        r = client.get(f"/eval/progress/{run_id}")
        assert "中断" in r.text
