"""对比分析路由：两侧 run 选择页 + 回归清单/增益表 HTMX 片段

对外契约：
- GET /compare：两个 completed run 下拉，默认预选 同 skill 的 baseline_run_id vs 最新 completed run
- POST /compare/view（HTMX 局部渲染进 #compare-result）：
  回归清单 compare_baseline(current=b, baseline=a) + 增益表 compare_control(b 双轨结果)
"""
from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse

from app.domain.compare import compare_baseline, compare_control
from app.domain.judge import JudgeResult
from app.web.deps import Deps
from app.web.repos.eval_repo import EvalRepo


def _run_label(run) -> str:
    """下拉选项标签：run#id · name vN · 数据集 · 完成时间"""
    return (
        f"run#{run['id']} · {run['skill_name']} v{run['skill_version_no']}"
        f" · {run['dataset_name']} · {run['finished_at'] or '-'}"
    )


def _judges_of(repo: EvalRepo, run_id: int) -> tuple[list, list[JudgeResult], list[JudgeResult]]:
    """取 run 的用例行与双轨 JudgeResult 列表（按 seq 对齐，跳过未裁判条目）

    返回 (run_cases 行, skill 裁判列表, control 裁判列表)；用例行与 skill 列表等长对齐，
    供回归条目反查 case_no 生成详情页链接。
    """
    rows = repo.run_cases(run_id)
    case_rows = []
    skill_judges: list[JudgeResult] = []
    control_judges: list[JudgeResult] = []
    for row in rows:
        if not row["skill_judge"] or row["skill_judge"] == "{}":
            continue
        case_rows.append(row)
        skill_judges.append(JudgeResult.model_validate_json(row["skill_judge"]))
        if row["control_judge"] and row["control_judge"] != "{}":
            control_judges.append(JudgeResult.model_validate_json(row["control_judge"]))
    return case_rows, skill_judges, control_judges


def build_router(deps: Deps) -> APIRouter:
    """对比分析路由工厂：通过 deps 取连接与模板"""
    router = APIRouter()
    repo = EvalRepo(deps.conn)

    @router.get("/compare")
    def compare_page(request: Request) -> HTMLResponse:
        """两侧 run 选择页：默认预选 基线 run vs 最新 completed run"""
        runs = repo.list_completed_runs()
        # 默认预选：最新 completed run 所属 skill 的 baseline_run_id 作 a 侧，最新 run 作 b 侧
        default_a: int | None = None
        default_b: int | None = None
        if runs:
            latest = runs[0]
            default_b = int(latest["id"])
            skill_row = repo.get_skill_by_version(int(latest["skill_version_id"]))
            baseline_run_id = skill_row["baseline_run_id"]
            if baseline_run_id is not None and any(
                int(r["id"]) == int(baseline_run_id) for r in runs
            ):
                default_a = int(baseline_run_id)
        options = [
            {
                "id": int(run["id"]),
                "label": _run_label(run),
                "selected_a": default_a is not None and int(run["id"]) == default_a,
                "selected_b": default_b is not None and int(run["id"]) == default_b,
            }
            for run in runs
        ]
        return deps.templates.TemplateResponse(
            request,
            "compare.html",
            {"title": "对比分析", "options": options},
        )

    @router.post("/compare/view")
    def compare_view(
        request: Request, a: int = Form(...), b: int = Form(...)
    ) -> HTMLResponse:
        """对比结果片段：回归清单（a=基线侧）+ 增益表 + 数据集不一致提示"""
        try:
            run_a = repo.get_run(a)
            run_b = repo.get_run(b)
        except LookupError:
            raise HTTPException(status_code=404, detail="run not found") from None
        case_rows_b, skill_b, control_b = _judges_of(repo, b)
        _, skill_a, _ = _judges_of(repo, a)
        regression = compare_baseline(current=skill_b, baseline=skill_a)
        # 回归条目反查 b 侧 case_no（judge.case_id 与快照 case_no 同源，按 seq 对齐 zip）
        case_no_by_id = {
            judge.case_id: row["case_no"] for row, judge in zip(case_rows_b, skill_b)
        }
        diff_rows = [
            {
                "case_no": case_no_by_id.get(d.case_id, d.case_id),
                "baseline_passed": d.baseline_passed,
                "current_passed": d.current_passed,
                "baseline_score": d.baseline_score,
                "current_score": d.current_score,
            }
            for d in regression.diffs
            if d.regression
        ]
        # 增益表：b 侧 skill 组 vs 裸模型对照组（逐维度 delta 已由 domain 按键排序）
        ab = compare_control(skill=skill_b, control=control_b)
        dataset_mismatch = int(run_a["dataset_id"]) != int(run_b["dataset_id"])
        return deps.templates.TemplateResponse(
            request,
            "compare_result.html",
            {
                "a": a,
                "b": b,
                "regression_count": regression.regression_count,
                "skipped_cases": regression.skipped_cases,
                "diff_rows": diff_rows,
                "ab": ab,
                "dataset_mismatch": dataset_mismatch,
            },
        )

    return router
