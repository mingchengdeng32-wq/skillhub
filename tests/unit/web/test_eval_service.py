"""评测编排测试：物化规则（Step 1）+ EvalService 快照/编排/基线（Step 2）"""
import json

import pytest

from app.domain.case import EvalCase, JudgeConfig, KeywordAssertion
from app.domain.judge import CompositeJudge, JudgeResult, RuleJudge
from app.domain.runner import CaseExecution
from app.web.services.eval_service import AlreadyRunningError, materialize

from .conftest import CASES_ONE_MISSING_YAML, EvalEnv

CASE = EvalCase(
    id="c1",
    input_text="x",
    context={},
    judge_config=JudgeConfig(assertions=[KeywordAssertion(keywords=["驳回"], mode="include")]),
)


def test_materialize_execution_error_synthetic_result():
    jr = materialize(
        CASE,
        CaseExecution(case_id="c1", error="missing_variable:b"),
        CompositeJudge(RuleJudge()),
    )
    assert jr.passed is False and jr.score == 0.0 and jr.case_id == "c1"
    assert jr.error == "missing_variable:b" and jr.dimensions == {}


def test_materialize_normal_path_judges_output():
    jr = materialize(
        CASE,
        CaseExecution(case_id="c1", actual_output="审核驳回"),
        CompositeJudge(RuleJudge()),
    )
    assert jr.error is None and jr.passed is True
    assert jr.dimensions.get("correctness") is True


def test_materialize_judge_error_keeps_domain_semantics():
    # 裁判出错走 CompositeJudge 既有语义（断言失败即 passed=False），不另造
    jr = materialize(
        CASE,
        CaseExecution(case_id="c1", actual_output="随便"),
        CompositeJudge(RuleJudge()),
    )
    assert jr.error is None and jr.passed is False


def test_run_executes_both_tracks_and_writes_report(eval_env, monkeypatch):
    svc = eval_env.svc
    monkeypatch.setattr(
        "app.web.services.eval_service.HttpGateway", lambda *a, **k: eval_env.gateway
    )
    run_id = svc.start_run(eval_env.skill_version_id, eval_env.dataset_id)
    eval_env.await_run(run_id)
    run = svc.repo.get_run(run_id)
    report = json.loads(run["report"])
    assert run["status"] == "completed"
    assert report["eval_report"]["total_cases"] == 2
    assert report["errored"] == 0
    # 无基线 → regression 为 null，ab_delta 存在
    assert report["regression"] is None
    assert "delta_total" in report["ab_delta"]
    rows = svc.repo.run_cases(run_id)
    assert len(rows) == 2
    assert all(r["skill_judge"] and r["control_judge"] for r in rows)
    snap = json.loads(rows[0]["case_snapshot"])
    assert "rendered_prompt" in snap and "model_config" in snap
    assert snap["skill"]["name"] == "报销审核"
    # 首次运行无回归 → 成为基线
    skill_row = svc.repo.get_skill_by_version(eval_env.skill_version_id)
    assert skill_row["baseline_run_id"] == run_id


def test_second_run_blocked_while_first_running(eval_env, monkeypatch):
    monkeypatch.setattr(
        "app.web.services.eval_service.HttpGateway", lambda *a, **k: eval_env.gateway
    )
    eval_env.svc.start_run(eval_env.skill_version_id, eval_env.dataset_id)
    with pytest.raises(AlreadyRunningError):
        eval_env.svc.start_run(eval_env.skill_version_id, eval_env.dataset_id)


def test_errored_case_excluded_from_pass_rate(tmp_path, monkeypatch):
    # 一条用例 context 缺 required 变量 → 该条 error，摘要 errored=1，展示口径剔除分母
    env = EvalEnv(tmp_path, cases_yaml=CASES_ONE_MISSING_YAML)
    monkeypatch.setattr(
        "app.web.services.eval_service.HttpGateway", lambda *a, **k: env.gateway
    )
    run_id = env.svc.start_run(env.skill_version_id, env.dataset_id)
    env.await_run(run_id)
    summary = env.svc.run_summary(run_id)
    assert summary["errored"] == 1
    assert summary["total_cases"] == 3
    assert summary["passed_cases"] == 2
    # 展示口径 pass_rate = passed / (total - errored) = 2/2 = 1.0
    assert summary["pass_rate"] == 1.0


def test_progress_counts_judged_cases(eval_env, monkeypatch):
    monkeypatch.setattr(
        "app.web.services.eval_service.HttpGateway", lambda *a, **k: eval_env.gateway
    )
    run_id = eval_env.svc.start_run(eval_env.skill_version_id, eval_env.dataset_id)
    p = eval_env.svc.progress(run_id)
    assert p["status"] == "running" and p["done"] == 0 and p["total"] == 2
    eval_env.await_run(run_id)
    p = eval_env.svc.progress(run_id)
    assert p["status"] == "completed" and p["done"] == 2 and p["total"] == 2


def test_run_summary_fields_and_second_run_regression(eval_env, monkeypatch):
    """第二跑对比基线：同快照同伪网关 → 回归 0 条且基线指针更新到新 run"""
    monkeypatch.setattr(
        "app.web.services.eval_service.HttpGateway", lambda *a, **k: eval_env.gateway
    )
    first = eval_env.svc.start_run(eval_env.skill_version_id, eval_env.dataset_id)
    eval_env.await_run(first)
    second = eval_env.svc.start_run(eval_env.skill_version_id, eval_env.dataset_id)
    eval_env.await_run(second)
    summary = eval_env.svc.run_summary(second)
    assert summary["skill_label"] == "报销审核 v1"
    assert summary["dataset_name"] == "报销数据集"
    assert summary["total_score"] == 1.0
    assert summary["regression_ok"] is True
    assert summary["regression_count"] == 0
    assert summary["delta_total"] == 0.0  # 对照组同输出 → 无增益
    assert summary["finished_at"]
    # 无回归 → 基线指针前进到第二跑
    skill_row = eval_env.svc.repo.get_skill_by_version(eval_env.skill_version_id)
    assert skill_row["baseline_run_id"] == second


def test_workflow_skill_rejected(tmp_path, monkeypatch):
    """workflow 类 skill 在 Phase 2 显式拒绝平台内评测"""
    env = EvalEnv(tmp_path)
    skill_id = env.svc.skill_repo.find_by_name("报销审核")["id"]
    version_no = env.svc.skill_repo.add_version(
        skill_id,
        "workflow",
        '{"name":"报销审核","skill_type":"workflow","workflow_def":{"steps":[]},'
        '"model_defaults":{"model":"qwen-max"}}',
    )
    version_id = int(env.svc.skill_repo.get_version_by_no(skill_id, version_no)["id"])
    monkeypatch.setattr(
        "app.web.services.eval_service.HttpGateway", lambda *a, **k: env.gateway
    )
    with pytest.raises(ValueError, match="Phase 3"):
        env.svc.start_run(version_id, env.dataset_id)


def test_empty_dataset_rejected(eval_env, monkeypatch):
    from app.web.repos.dataset_repo import DatasetRepo

    empty_id = DatasetRepo(eval_env.conn).create_dataset("空数据集", "")
    with pytest.raises(ValueError):
        eval_env.svc.start_run(eval_env.skill_version_id, empty_id)


def test_judge_results_roundtrip_through_report(eval_env, monkeypatch):
    """skill_judge 落库 JSON 可被 JudgeResult 反序列化（T6 报告页依赖此契约）"""
    monkeypatch.setattr(
        "app.web.services.eval_service.HttpGateway", lambda *a, **k: eval_env.gateway
    )
    run_id = eval_env.svc.start_run(eval_env.skill_version_id, eval_env.dataset_id)
    eval_env.await_run(run_id)
    for row in eval_env.svc.repo.run_cases(run_id):
        jr = JudgeResult.model_validate_json(row["skill_judge"])
        assert jr.case_id in ("c1", "c2") and jr.passed is True
