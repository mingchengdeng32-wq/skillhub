"""对比分析集成测试：回归清单 / 增益表 / 数据集不一致提示 / 默认预选

复用 T6 的落库约定手工构造 completed run（不触发真实评测）：
runs.report JSON + run_cases 快照/双轨结果列；run id 按创建顺序即 1、2…
"""
import json

import pytest
from fastapi.testclient import TestClient

from app.web.main import create_app
from tests.unit.web.conftest import EvalEnv


def _judge(case_id: str, passed: bool, score: float, dimensions: dict | None = None) -> dict:
    """按 T5 JudgeResult 落库 JSON 契约构造一条裁判结果"""
    return {
        "case_id": case_id,
        "assertions": [],
        "rules_passed": passed,
        "llm_score": None,
        "llm_reason": None,
        "passed": passed,
        "score": score,
        "error": None,
        "dimensions": dimensions or {},
    }


def _snapshot(case_no: str, input_text: str) -> str:
    """按 T5 快照固化契约构造 case_snapshot JSON"""
    return json.dumps(
        {
            "case": {
                "id": case_no,
                "input_text": input_text,
                "context": {"input_text": input_text},
                "expected_output": "审核驳回",
                "judge_config": {"assertions": [], "llm": None, "rules": {}},
            },
            "rendered_prompt": f"请审核：{input_text}",
            "skill": {"name": "报销审核", "version_no": 1, "skill_type": "prompt"},
            "model_config": {"model": "qwen-max", "temperature": 0.0, "max_tokens": 1024},
        },
        ensure_ascii=False,
    )


def _report(run_id: int) -> str:
    """按 T5 runs.report JSON 契约构造一份最简报告"""
    return json.dumps(
        {"eval_report": {"run_id": str(run_id), "total_cases": 2, "passed_cases": 2}},
        ensure_ascii=False,
    )


def _seed_run(
    env: EvalEnv,
    cases: list[dict],
    dataset_id: int | None = None,
    baseline_run_id: int | None = None,
) -> int:
    """手工造一个 completed run：快照 + 双轨裁判结果，按 T5 落库约定写库"""
    repo = env.svc.repo
    run_id = repo.create_run(
        env.skill_version_id, dataset_id or env.dataset_id, baseline_run_id
    )
    for c in cases:
        pk = repo.add_run_case(run_id, c["seq"], c["case_no"], _snapshot(c["case_no"], c["input_text"]))
        repo.update_run_case(
            pk,
            "skill 输出内容",
            "对照组输出内容",
            json.dumps({"case_id": c["case_no"], "actual_output": "", "error": None, "latency_ms": 100, "prompt_tokens": 10, "completion_tokens": 5}, ensure_ascii=False),
            json.dumps({"case_id": c["case_no"], "actual_output": "", "error": None, "latency_ms": 100, "prompt_tokens": 10, "completion_tokens": 5}, ensure_ascii=False),
            json.dumps(c["skill_judge"], ensure_ascii=False),
            json.dumps(c["control_judge"], ensure_ascii=False),
        )
    repo.finish_run(run_id, _report(run_id))
    return run_id


def _client_env(tmp_path, monkeypatch) -> tuple[TestClient, EvalEnv]:
    """共享同一 db 文件的应用客户端 + 预置 skill/数据集"""
    db_path = tmp_path / "app.db"
    client = TestClient(create_app(db_path))
    env = EvalEnv(tmp_path, db_path=db_path)
    return client, env


# 同 skill 两轮：run#1 基线全过，run#2 改坏 responder 致 c2 翻转（维度准确性受损）
_TWO_RUNS_CASES = {
    "baseline": [
        {"seq": 1, "case_no": "c1", "input_text": "差旅费",
         "skill_judge": _judge("c1", True, 0.8, {"准确性": True}),
         "control_judge": _judge("c1", True, 0.5)},
        {"seq": 2, "case_no": "c2", "input_text": "办公用品",
         "skill_judge": _judge("c2", True, 0.8, {"准确性": True}),
         "control_judge": _judge("c2", True, 0.5)},
    ],
    "current": [
        {"seq": 1, "case_no": "c1", "input_text": "差旅费",
         "skill_judge": _judge("c1", True, 0.8, {"准确性": True}),
         "control_judge": _judge("c1", True, 0.5)},
        {"seq": 2, "case_no": "c2", "input_text": "办公用品",
         "skill_judge": _judge("c2", False, 0.2, {"准确性": False}),
         "control_judge": _judge("c2", True, 0.5)},
    ],
}


@pytest.fixture
def make_two_runs(tmp_path, monkeypatch):
    """同 skill：基线 run（全过）+ 新 run（c2 翻转），并设置 skills.baseline_run_id"""
    client, env = _client_env(tmp_path, monkeypatch)
    baseline_id = _seed_run(env, _TWO_RUNS_CASES["baseline"])
    _seed_run(env, _TWO_RUNS_CASES["current"], baseline_run_id=baseline_id)
    skill = env.svc.repo.get_skill_by_version(env.skill_version_id)
    env.svc.repo.set_baseline(int(skill["id"]), baseline_id)
    return client


@pytest.fixture
def make_two_runs_diff_datasets(tmp_path, monkeypatch):
    """同 skill 但两个 run 用不同数据集（另建数据集 id 不同）"""
    client, env = _client_env(tmp_path, monkeypatch)
    other_dataset_id = env.svc.repo.conn.execute(
        "INSERT INTO datasets(name, description) VALUES('其他数据集', '')"
    ).lastrowid
    env.svc.repo.conn.commit()
    _seed_run(env, _TWO_RUNS_CASES["baseline"])
    _seed_run(env, _TWO_RUNS_CASES["current"], dataset_id=int(other_dataset_id))
    return client


# ---------- POST /compare/view ----------

def test_compare_shows_regression_and_uplift(make_two_runs):
    r = make_two_runs.post("/compare/view", data={"a": "1", "b": "2"})
    assert r.status_code == 200
    # 回归清单标题与翻转用例，条目链到 T6 详情页 ?case= 自动展开
    assert "回归" in r.text
    assert "c2" in r.text
    assert "/runs/2?case=c2" in r.text
    # 增益表：skill vs control 总分与 delta
    assert "delta" in r.text.lower()


def test_compare_warns_on_dataset_mismatch(make_two_runs_diff_datasets):
    r = make_two_runs_diff_datasets.post("/compare/view", data={"a": "1", "b": "2"})
    assert r.status_code == 200
    assert "不同数据集" in r.text


def test_compare_same_run_no_regression(make_two_runs):
    r = make_two_runs.post("/compare/view", data={"a": "1", "b": "1"})
    assert r.status_code == 200
    assert "无回归" in r.text


# ---------- GET /compare ----------

def test_compare_page_renders_dropdowns_with_default_preselect(make_two_runs):
    r = make_two_runs.get("/compare")
    assert r.status_code == 200
    # 下拉选项标签格式：run#id · name vN · 数据集 · 时间
    assert "run#1" in r.text and "报销审核" in r.text and "报销数据集" in r.text
    # 默认预选：a=skills.baseline_run_id（run#1），b=最新 completed run（run#2）
    assert r.text.count("selected") == 2
    assert '<option value="1" selected>' in r.text
    assert '<option value="2" selected>' in r.text
    # 结果渲染挂载点
    assert 'id="compare-result"' in r.text
