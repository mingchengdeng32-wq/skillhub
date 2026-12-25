"""报告中心集成测试：列表页 / 详情页 / 复现片段 + classify/humanize_error 单元契约

复用 T5 的 EvalEnv 预置 skill/数据集；run 数据直接按 T5 落库约定手工构造
（runs.report JSON + run_cases 快照列），不依赖网关真实执行，三态用例确定可造。
"""
import json

from fastapi.testclient import TestClient

from app.web.main import create_app
from tests.unit.web.conftest import EvalEnv
from app.web.routes.report_routes import classify, humanize_error


def _judge(
    case_id: str,
    passed: bool,
    score: float,
    error: str | None = None,
    assertions: list | None = None,
    llm_score: float | None = None,
    llm_reason: str | None = None,
) -> dict:
    """按 T5 JudgeResult 落库 JSON 契约构造一条裁判结果"""
    return {
        "case_id": case_id,
        "assertions": assertions or [],
        "rules_passed": passed,
        "llm_score": llm_score,
        "llm_reason": llm_reason,
        "passed": passed,
        "score": score,
        "error": error,
        "dimensions": {},
    }


def _exec(case_id: str, actual_output: str = "", error: str | None = None) -> dict:
    """按 T5 CaseExecution 落库 JSON 契约构造一条执行记录"""
    return {
        "case_id": case_id,
        "actual_output": actual_output,
        "error": error,
        "latency_ms": 100,
        "prompt_tokens": 10,
        "completion_tokens": 5,
    }


def _report(
    run_id: int,
    passed_cases: int,
    total_cases: int,
    total_score: float = 0.6,
    regression: dict | None = None,
    errored: int = 0,
) -> str:
    """按 T5 runs.report JSON 契约构造一份报告"""
    return json.dumps(
        {
            "eval_report": {
                "run_id": str(run_id),
                "total_score": total_score,
                "pass_rate": round(passed_cases / total_cases, 4) if total_cases else 0.0,
                "dimension_scores": [{"name": "准确性", "score": total_score, "weight": 1.0}],
                "total_cases": total_cases,
                "passed_cases": passed_cases,
            },
            "regression": regression,
            "ab_delta": {"delta_total": 0.1, "skill_total": total_score, "control_total": total_score - 0.1},
            "errored": errored,
        },
        ensure_ascii=False,
    )


def _snapshot(case_no: str, input_text: str, expected: str = "期望结果") -> str:
    """按 T5 快照固化契约构造 case_snapshot JSON"""
    return json.dumps(
        {
            "case": {
                "id": case_no,
                "input_text": input_text,
                "context": {"input_text": input_text},
                "expected_output": expected,
                "judge_config": {"assertions": [], "llm": None, "rules": {}},
            },
            "rendered_prompt": f"请审核：{input_text}",
            "skill": {"name": "报销审核", "version_no": 1, "skill_type": "prompt"},
            "model_config": {"model": "qwen-max", "temperature": 0.0, "max_tokens": 1024},
        },
        ensure_ascii=False,
    )


def _seed_run(env: EvalEnv, cases: list[dict], report: str, baseline_run_id: int | None = None) -> int:
    """手工造一个 completed run：快照 + 双轨结果 + 报告，按 T5 落库约定写库"""
    repo = env.svc.repo
    run_id = repo.create_run(env.skill_version_id, env.dataset_id, baseline_run_id)
    for c in cases:
        pk = repo.add_run_case(run_id, c["seq"], c["case_no"], _snapshot(c["case_no"], c["input_text"], c.get("expected", "期望结果")))
        repo.update_run_case(
            pk,
            c.get("skill_output", "skill 输出内容"),
            c.get("control_output", "对照组输出内容"),
            json.dumps(c.get("skill_exec") or _exec(c["case_no"], c.get("skill_output", "")), ensure_ascii=False),
            json.dumps(c.get("control_exec") or _exec(c["case_no"], c.get("control_output", "")), ensure_ascii=False),
            json.dumps(c["skill_judge"], ensure_ascii=False),
            json.dumps(c.get("control_judge") or _judge(c["case_no"], True, 0.5), ensure_ascii=False),
        )
    repo.finish_run(run_id, report)
    return run_id


def _client_env(tmp_path, monkeypatch) -> tuple[TestClient, EvalEnv]:
    """共享同一 db 文件的应用客户端 + 预置 skill/数据集（不触发真实评测）"""
    db_path = tmp_path / "app.db"
    client = TestClient(create_app(db_path))
    env = EvalEnv(tmp_path, db_path=db_path)
    return client, env


# ---------- Step 1: classify 契约 ----------

def test_classify_error_when_execution_failed():
    assert classify({"passed": True, "error": None}, {"error": "gateway_error:timeout"}) == "error"


def test_classify_passed_failed_by_judge():
    assert classify({"passed": True, "error": None}, {"error": None}) == "passed"
    assert classify({"passed": False, "error": None}, {"error": None}) == "failed"
    assert classify({"passed": False, "error": "judge_error"}, {"error": None}) == "failed"


# ---------- humanize_error 契约 ----------

def test_humanize_error_known_prefixes():
    assert humanize_error("gateway_error:timeout") == "模型网关超时（30 秒无响应）"
    assert humanize_error("gateway_error:rate_limit") == "模型网关调用失败"
    assert humanize_error("missing_variable:input_text") == "缺少输入变量 input_text，请检查数据集该用例的变量"
    assert humanize_error("unsupported_skill_type:workflow") == "该 skill 类型暂不支持平台内评测"


def test_humanize_error_unknown_kept_verbatim():
    assert humanize_error("unexpected:ValueError") == "unexpected:ValueError"


# ---------- 列表页 ----------

def test_runs_list_shows_conclusion_labels(tmp_path, monkeypatch):
    client, env = _client_env(tmp_path, monkeypatch)
    # 首次运行（regression=None）
    first_id = _seed_run(env, [{"seq": 1, "case_no": "c1", "input_text": "差旅费", "skill_judge": _judge("c1", True, 0.8)}], _report(1, 1, 1))
    # 无回归（regression.ok=True）
    _seed_run(env, [{"seq": 1, "case_no": "c1", "input_text": "差旅费", "skill_judge": _judge("c1", True, 0.8)}], _report(2, 1, 1, regression={"ok": True, "regression_count": 0, "diffs": [], "skipped_cases": []}), first_id)
    # 有回归 2 条
    _seed_run(env, [{"seq": 1, "case_no": "c1", "input_text": "差旅费", "skill_judge": _judge("c1", False, 0.2)}], _report(3, 0, 1, regression={"ok": False, "regression_count": 2, "diffs": [], "skipped_cases": []}), first_id)
    # 中断 run
    env.svc.repo.create_run(env.skill_version_id, env.dataset_id, None)
    env.svc.repo.interrupt_run(4)
    r = client.get("/runs")
    assert r.status_code == 200
    assert "首次运行" in r.text
    assert "无回归" in r.text
    assert "有回归 ❌ 2 条" in r.text
    assert "中断" in r.text
    # 列表含 skill 名称/版本与数据集名称
    assert "报销审核" in r.text and "报销数据集" in r.text
    # 详情页链接
    assert f"/runs/{first_id}" in r.text


def test_runs_list_empty_state(tmp_path, monkeypatch):
    client, _ = _client_env(tmp_path, monkeypatch)
    r = client.get("/runs")
    assert r.status_code == 200
    assert "还没有评测记录" in r.text


def test_runs_list_pass_rate_excludes_errored(tmp_path, monkeypatch):
    """列表页通过率与详情页同口径：剔除出错条（spec §5），不得渲染 stored pass_rate"""
    client, env = _client_env(tmp_path, monkeypatch)
    _seed_run(env, _three_state_run_cases(), _report(1, 1, 3, errored=1))
    r = client.get("/runs")
    assert r.status_code == 200
    # 1 通过 / 3 总条 / 1 出错：stored 33.3%（含出错条分母），展示口径 50.0%
    assert "50.0%" in r.text
    assert "33.3%" not in r.text


# ---------- 详情页 ----------

def _three_state_run_cases() -> list[dict]:
    """1 通过 + 1 失败 + 1 出错的三态用例集（_three_state_run 与列表页断言复用）"""
    return [
        {
            "seq": 1, "case_no": "c1", "input_text": "差旅费报销",
            "skill_output": "skill 同意该报销",
            "control_output": "对照组同意该报销",
            "skill_exec": _exec("c1", "skill 同意该报销"),
            "skill_judge": _judge(
                "c1", True, 0.9,
                assertions=[
                    {"type": "keyword", "passed": True, "expected": "同意", "actual": "skill 同意该报销", "detail": "包含关键词"},
                    {"type": "keyword", "passed": False, "expected": "驳回", "actual": "skill 同意该报销", "detail": "缺少关键词"},
                ],
                llm_score=0.9, llm_reason="结论明确",
            ),
        },
        {
            "seq": 2, "case_no": "c2", "input_text": "办公用品报销",
            "skill_output": "skill 驳回该报销",
            "skill_judge": _judge("c2", False, 0.3, error="judge_error"),
        },
        {
            "seq": 3, "case_no": "c3", "input_text": "招待费报销",
            "skill_output": "",
            "skill_exec": _exec("c3", "", error="missing_variable:input_text"),
            "skill_judge": _judge("c3", False, 0.0, error="missing_variable:input_text"),
        },
    ]


def _three_state_run(env: EvalEnv) -> int:
    """1 通过 + 1 失败 + 1 出错的 completed run（首次运行）"""
    return _seed_run(env, _three_state_run_cases(), _report(1, 1, 3, errored=1))


def test_run_detail_three_states_and_assertions(tmp_path, monkeypatch):
    client, env = _client_env(tmp_path, monkeypatch)
    run_id = _three_state_run(env)
    r = client.get(f"/runs/{run_id}")
    assert r.status_code == 200
    # 三态徽标
    assert "通过" in r.text and "未通过" in r.text and "执行出错" in r.text
    # 断言明细表内容与 ✓✗
    assert "包含关键词" in r.text and "缺少关键词" in r.text
    assert "✓" in r.text and "✗" in r.text
    # LLM 裁判块
    assert "0.9" in r.text and "结论明确" in r.text
    # 人话错误文案
    assert "缺少输入变量 input_text，请检查数据集该用例的变量" in r.text
    # 全量输出 <pre> 与摘要
    assert "<pre>" in r.text and "skill 同意该报销" in r.text
    assert "首次运行" in r.text
    # 懒加载复现片段
    assert f'hx-get="/runs/{run_id}/cases/1/repro"' in r.text


def test_run_detail_case_query_opens_matching_details(tmp_path, monkeypatch):
    client, env = _client_env(tmp_path, monkeypatch)
    run_id = _three_state_run(env)
    r = client.get(f"/runs/{run_id}?case=c2")
    assert r.status_code == 200
    # 仅匹配 case_no 的那条 <details> 带 open 属性
    assert r.text.count("<details open") == 1


def test_run_detail_pass_rate_shares_denominator_with_fraction(tmp_path, monkeypatch):
    """errored>0 时百分比必须与分式同分母（剔除出错条，spec §5），旧码会显示 33.3%（1/2）自相矛盾"""
    client, env = _client_env(tmp_path, monkeypatch)
    run_id = _three_state_run(env)  # 1 通过 / 3 总条 / 1 出错 → stored 33.3%，展示口径 50%
    r = client.get(f"/runs/{run_id}")
    assert r.status_code == 200
    assert "50.0%" in r.text and "（1/2）" in r.text
    assert "33.3%" not in r.text


def test_interrupted_run_unjudged_case_shows_not_executed(tmp_path, monkeypatch):
    """中断 run 未裁判用例（skill_judge 为 '{}'）应显示灰「未执行」，不得标红「未通过」"""
    client, env = _client_env(tmp_path, monkeypatch)
    repo = env.svc.repo
    run_id = repo.create_run(env.skill_version_id, env.dataset_id, None)
    # 造一条已判（通过）与一条未判的 run_case，再标记中断
    pk = repo.add_run_case(run_id, 1, "c1", _snapshot("c1", "差旅费"))
    repo.update_run_case(
        pk, "skill 输出", "对照输出",
        json.dumps(_exec("c1", "skill 输出"), ensure_ascii=False),
        json.dumps(_exec("c1", "对照输出"), ensure_ascii=False),
        json.dumps(_judge("c1", True, 0.8), ensure_ascii=False),
        json.dumps(_judge("c1", True, 0.5), ensure_ascii=False),
    )
    repo.add_run_case(run_id, 2, "c2", _snapshot("c2", "办公用品"))
    repo.interrupt_run(run_id)
    r = client.get(f"/runs/{run_id}")
    assert r.status_code == 200
    assert "未执行" in r.text
    assert "未通过" not in r.text


def test_repro_fragment_renders_snapshot(tmp_path, monkeypatch):
    client, env = _client_env(tmp_path, monkeypatch)
    run_id = _three_state_run(env)
    r = client.get(f"/runs/{run_id}/cases/1/repro")
    assert r.status_code == 200
    assert "rendered_prompt" in r.text
    assert "请审核：差旅费报销" in r.text
    assert "model_config" in r.text


def test_repro_fragment_404_for_unknown_seq(tmp_path, monkeypatch):
    client, env = _client_env(tmp_path, monkeypatch)
    run_id = _three_state_run(env)
    r = client.get(f"/runs/{run_id}/cases/99/repro")
    assert r.status_code == 404


def test_run_detail_regression_and_baseline_labels(tmp_path, monkeypatch):
    client, env = _client_env(tmp_path, monkeypatch)
    first_id = _seed_run(env, [{"seq": 1, "case_no": "c1", "input_text": "差旅费", "skill_judge": _judge("c1", True, 0.8)}], _report(1, 1, 1))
    run_id = _seed_run(
        env,
        [{"seq": 1, "case_no": "c1", "input_text": "差旅费", "skill_judge": _judge("c1", False, 0.2)}],
        _report(2, 0, 1, regression={"ok": False, "regression_count": 1, "diffs": [{"case_id": "c1", "baseline_passed": True}], "skipped_cases": []}),
        first_id,
    )
    r = client.get(f"/runs/{run_id}")
    assert r.status_code == 200
    assert "有回归 ❌ 1 条" in r.text
    assert "基线" in r.text and "报销审核 v1" in r.text
