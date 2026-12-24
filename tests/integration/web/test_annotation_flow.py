"""标注闭环集成测试：报告页标注 → 数据集待处理角标 → 队列处置（采纳/拒绝/转交）

复用 T5/T7 的 EvalEnv 与手工造 run 约定，不触发真实网关执行。
钉死的实现取舍：
- 重复标注 = 更新备注，片段文案「已标注（更新备注）」；
- 拒绝必须填理由，空理由 400；
- 反馈只能处置一次，重复处置 400（不区分动作）。
"""
import pytest

from app.web.repos.dataset_repo import DatasetRepo
from tests.integration.web.test_report_pages import (
    _client_env,
    _judge,
    _report,
    _seed_run,
)


@pytest.fixture
def env_client(tmp_path, monkeypatch):
    """共享同一库的应用客户端 + 预置环境（标注流全部用例共用）"""
    return _client_env(tmp_path, monkeypatch)


@pytest.fixture
def client(env_client):
    return env_client[0]


@pytest.fixture
def make_completed_run(env_client):
    """造一个含 1 条未通过用例的 completed run，返回 (run_id, dataset_id)"""
    _, env = env_client
    rid = _seed_run(
        env,
        [{"seq": 1, "case_no": "c1", "input_text": "差旅费", "skill_judge": _judge("c1", False, 0.2)}],
        _report(1, 0, 1),
    )
    return rid, env.dataset_id


# ---------- 报告页标注 ----------

def test_annotate_then_pending_badge_then_adopt(make_completed_run, client):
    rid, ds = make_completed_run
    # 1. 报告页标注：片段返回「已标注」
    r = client.post(f"/runs/{rid}/cases/1/annotate", data={"note": "业务上可接受"})
    assert r.status_code == 200
    assert "已标注" in r.text
    # 2. 数据集详情出现待处理反馈角标
    page = client.get(f"/datasets/{ds}")
    assert "1 条待处理反馈" in page.text
    # 3. 采纳 → 302 跳到该用例编辑页
    r = client.post("/annotations/1/resolve", data={"action": "adopt"},
                    follow_redirects=False)
    assert r.status_code == 302
    assert f"/datasets/{ds}/cases/" in r.headers["location"]
    assert "from_annotation=1" in r.headers["location"]
    # 4. 编辑页带回标注来源，保存后反馈落定「已采纳」
    edit_page = client.get(r.headers["location"])
    assert edit_page.status_code == 200
    assert 'name="from_annotation" value="1"' in edit_page.text
    r = client.post(
        r.headers["location"],
        data={
            "case_no": "c1", "input_text": "差旅费", "context": "{}",
            "expected_output": "审核驳回", "threshold": "0.8", "rubric": "",
            "from_annotation": "1",
        },
        follow_redirects=False,
    )
    assert r.status_code == 302
    # 5. 处置完毕后待处理角标消失
    page = client.get(f"/datasets/{ds}")
    assert "1 条待处理反馈" not in page.text
    # 6. 重复处置 → 400（实现钉死：反馈只能处置一次）
    r2 = client.post("/annotations/1/resolve",
                     data={"action": "reject", "note": "标准不能降"},
                     follow_redirects=False)
    assert r2.status_code == 400


def test_annotate_requires_existing_run_case(make_completed_run, client):
    rid, _ = make_completed_run
    r = client.post(f"/runs/{rid}/cases/99/annotate", data={"note": "x"})
    assert r.status_code == 404


def test_repeat_annotation_updates_note(make_completed_run, client):
    rid, _ = make_completed_run
    r = client.post(f"/runs/{rid}/cases/1/annotate", data={"note": "第一次"})
    assert "已标注" in r.text
    r = client.post(f"/runs/{rid}/cases/1/annotate", data={"note": "第二次"})
    assert "已标注（更新备注）" in r.text
    # 详情页对已标注用例显示备注
    page = client.get(f"/runs/{rid}")
    assert "第二次" in page.text


def test_run_detail_shows_annotation_button(make_completed_run, client):
    rid, _ = make_completed_run
    page = client.get(f"/runs/{rid}")
    assert page.status_code == 200
    assert f'hx-post="/runs/{rid}/cases/1/annotate"' in page.text


# ---------- 队列处置 ----------

def test_reject_requires_note(make_completed_run, client):
    rid, ds = make_completed_run
    client.post(f"/runs/{rid}/cases/1/annotate", data={"note": "业务上可接受"})
    r = client.post("/annotations/1/resolve", data={"action": "reject", "note": ""},
                    follow_redirects=False)
    assert r.status_code == 400
    # 拒绝成功 → 角标消失
    r = client.post("/annotations/1/resolve",
                    data={"action": "reject", "note": "标准不能降"},
                    follow_redirects=False)
    assert r.status_code == 302
    page = client.get(f"/datasets/{ds}")
    assert "1 条待处理反馈" not in page.text


def test_escalate_marks_pending_for_engineer(make_completed_run, client):
    rid, ds = make_completed_run
    client.post(f"/runs/{rid}/cases/1/annotate", data={"note": "需要工程师看看"})
    r = client.post("/annotations/1/resolve", data={"action": "escalate"},
                    follow_redirects=False)
    assert r.status_code == 302
    page = client.get(f"/datasets/{ds}")
    assert "待 engineer 处理" in page.text
    # 普通待处理角标不再计数，但转交条目仍可见（单独样式）
    assert "1 条待处理反馈" not in page.text


def test_resolve_unknown_annotation_404(client):
    r = client.post("/annotations/999/resolve", data={"action": "escalate"})
    assert r.status_code == 404


def test_save_with_foreign_annotation_does_not_adopt(env_client, make_completed_run):
    """标注归属校验：from_annotation 指向其他数据集的反馈时，保存用例不得落定 adopted"""
    client, env = env_client
    rid, ds = make_completed_run
    client.post(f"/runs/{rid}/cases/1/annotate", data={"note": "跨数据集注入"})
    ds_b = DatasetRepo(env.conn).create_dataset("另一个数据集", "")
    r = client.post(
        f"/datasets/{ds_b}/cases/new",
        data={
            "case_no": "x1", "input_text": "无关用例", "context": "{}",
            "expected_output": "", "threshold": "0.8", "rubric": "",
            "from_annotation": "1",
        },
        follow_redirects=False,
    )
    assert r.status_code == 302
    # 反馈仍 pending：原数据集角标不消失，不会被错误落定
    page = client.get(f"/datasets/{ds}")
    assert "1 条待处理反馈" in page.text


def test_save_with_nonnumeric_annotation_saves_normally(env_client, make_completed_run):
    """非数字 from_annotation 视为缺省：正常保存，不 500"""
    client, _ = env_client
    rid, ds = make_completed_run
    r = client.post(
        f"/datasets/{ds}/cases/new",
        data={
            "case_no": "n1", "input_text": "新用例", "context": "{}",
            "expected_output": "审核驳回", "threshold": "0.8", "rubric": "",
            "from_annotation": "abc",
        },
        follow_redirects=False,
    )
    assert r.status_code == 302


def test_datasets_list_shows_pending_badge(make_completed_run, client):
    rid, ds = make_completed_run
    client.post(f"/runs/{rid}/cases/1/annotate", data={"note": "x"})
    page = client.get("/datasets")
    assert "1 条待处理反馈" in page.text
