"""报告中心路由：run 列表 / run 详情（逐用例下钻）/ 复现详情片段

对外契约（T7/T8 依赖）：
- classify(judge, exec_raw) -> "passed" | "failed" | "error" 三态归类
- humanize_error(prefix) -> 执行错误机器前缀的人话映射（前缀匹配）
- GET /runs、GET /runs/{run_id}、GET /runs/{run_id}/cases/{seq}/repro
- POST /runs/{run_id}/cases/{seq}/annotate（行内标注，返回 annotations.html 按钮区片段）
"""
import json

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse

from app.web.deps import Deps
from app.web.repos.dataset_repo import DatasetRepo
from app.web.repos.eval_repo import EvalRepo

# 执行错误人话映射表：(前缀, 文案模板)，按特异性降序做前缀匹配
_ERROR_MAP: list[tuple[str, str]] = [
    ("gateway_error:timeout", "模型网关超时（30 秒无响应）"),
    ("gateway_error:", "模型网关调用失败"),
    ("missing_variable:", "缺少输入变量 {rest}，请检查数据集该用例的变量"),
    ("unsupported_skill_type:", "该 skill 类型暂不支持平台内评测"),
]

# 三态徽标文案与样式（.ok/.bad/.warn 自 T1 起存在）
_STATE_LABELS: dict[str, tuple[str, str]] = {
    "passed": ("通过", "ok"),
    "failed": ("未通过", "bad"),
    "error": ("执行出错", "warn"),
    "not_executed": ("未执行", "muted"),
}


def pass_rate_display(eval_report: dict, errored: int) -> float | None:
    """展示口径通过率：剔除出错条后重算（spec §5），出错条不计入分母

    列表页与详情页共用此口径，stored pass_rate（分母含出错条）不得直接渲染。
    无报告或分母为空（全部出错/无条数）时返回 None，模板渲染 "-"。
    """
    denominator = int(eval_report.get("total_cases", 0)) - int(errored)
    if not eval_report or denominator <= 0:
        return None
    return round(int(eval_report.get("passed_cases", 0)) / denominator, 4)


def classify(judge: dict, exec_raw: dict) -> str:
    """单用例三态归类：执行层错误优先，其余以裁判 passed 为准

    exec_raw["error"] 非空 → "error"；否则 judge["passed"] 真值 → "passed"，否则 "failed"。
    """
    if exec_raw.get("error"):
        return "error"
    return "passed" if judge.get("passed") else "failed"


def humanize_error(prefix: str) -> str:
    """执行错误机器前缀 → 人话文案（前缀匹配，未知前缀原文返回）"""
    for head, template in _ERROR_MAP:
        if prefix.startswith(head):
            rest = prefix[len(head):]
            return template.format(rest=rest) if "{rest}" in template else template
    return prefix


def _run_conclusion(run_status: str, report: dict | None) -> tuple[str, str]:
    """列表页结论标签：(文案, css 类)。中断黄 / 无报告 - / 首次灰 / 无回归绿 / 有回归红"""
    if run_status == "interrupted":
        return ("中断", "warn")
    if report is None:
        return ("-", "")
    regression = report.get("regression")
    if regression is None:
        return ("首次运行", "")
    if regression.get("ok"):
        return ("无回归", "ok")
    return (f"有回归 ❌ {regression.get('regression_count', 0)} 条", "bad")


def _report_of(run) -> dict | None:
    """runs.report 列 JSON 解析，None 原样透传"""
    raw = run["report"]
    return json.loads(raw) if raw else None


def build_router(deps: Deps) -> APIRouter:
    """报告中心路由工厂：通过 deps 取连接与模板"""
    router = APIRouter()
    repo = EvalRepo(deps.conn)
    ds_repo = DatasetRepo(deps.conn)

    @router.get("/runs")
    def runs_page(request: Request) -> HTMLResponse:
        """run 列表：结论标签 + 空态引导"""
        rows = []
        for run in repo.list_runs():
            report = _report_of(run)
            label, css = _run_conclusion(str(run["status"]), report)
            eval_report = (report or {}).get("eval_report") or {}
            # 展示口径对齐 run_summary()/spec §5：与详情页共用 pass_rate_display，
            # 出错条不计入分母，stored pass_rate（含出错条）不直接上列表页
            rows.append(
                {
                    "run_id": run["id"],
                    "finished_at": run["finished_at"] or "-",
                    "skill_label": f"{run['skill_name']} v{run['skill_version_no']}",
                    "dataset_name": run["dataset_name"],
                    "total_score": eval_report.get("total_score"),
                    "pass_rate": pass_rate_display(eval_report, (report or {}).get("errored", 0)),
                    "label": label,
                    "label_css": css,
                }
            )
        return deps.templates.TemplateResponse(
            request, "runs.html", {"title": "报告中心", "runs": rows}
        )

    @router.get("/runs/{run_id}")
    def run_detail(request: Request, run_id: int) -> HTMLResponse:
        """run 详情：摘要条 + 分维度得分 + 逐用例下钻（零 JS 展开）"""
        try:
            run = repo.get_run(run_id)
        except LookupError:
            raise HTTPException(status_code=404, detail="run not found") from None
        report = _report_of(run)
        skill_row = repo.get_skill_by_version(int(run["skill_version_id"]))
        dataset_name = ds_repo.dataset_name(int(run["dataset_id"]))
        # 基线信息：有基线显示「基线：name vN」，首跑显示「首次运行」
        baseline_label = "首次运行"
        if run["baseline_run_id"] is not None:
            baseline = repo.get_run(int(run["baseline_run_id"]))
            b_skill = repo.get_skill_by_version(int(baseline["skill_version_id"]))
            baseline_label = f"基线：{b_skill['name']} v{b_skill['version_no']}"
        eval_report = (report or {}).get("eval_report") or {}
        errored = (report or {}).get("errored", 0)
        # 展示口径对齐 run_summary()/spec §5：执行出错条不计入通过率分母（共享 pass_rate_display）
        pass_rate = pass_rate_display(eval_report, errored)
        regression = (report or {}).get("regression") if report else None
        ab_delta = (report or {}).get("ab_delta") or {}
        cases = []
        for row in repo.run_cases(run_id):
            judge = json.loads(row["skill_judge"] or "{}")
            control_judge = json.loads(row["control_judge"] or "{}")
            exec_raw = json.loads(row["skill_raw"] or "{}")
            control_raw = json.loads(row["control_raw"] or "{}")
            snapshot = json.loads(row["case_snapshot"])
            case_info = snapshot.get("case") or {}
            state = classify(judge, exec_raw)
            if row["skill_judge"] == "{}":
                # 中断 run 的未裁判用例标灰「未执行」：判 `{}` 表示裁判从未写入，
                # 不得按未通过标红（红徽标意味着失败结论，中断并未产生结论）
                state = "not_executed"
            label, css = _STATE_LABELS[state]
            cases.append(
                {
                    "seq": row["seq"],
                    "case_no": row["case_no"],
                    "state": state,
                    "state_label": label,
                    "state_css": css,
                    "output_preview": (row["skill_output"] or "")[:120],
                    "score": judge.get("score") if judge else None,
                    "case_input": case_info.get("input_text", ""),
                    "expected_output": case_info.get("expected_output", ""),
                    "skill_output": row["skill_output"] or "",
                    "control_output": row["control_output"] or "",
                    "assertions": judge.get("assertions") or [],
                    "llm_score": judge.get("llm_score"),
                    "llm_reason": judge.get("llm_reason"),
                    "exec_error": exec_raw.get("error") or "",
                    "exec_error_human": (
                        humanize_error(exec_raw["error"]) if exec_raw.get("error") else ""
                    ),
                    "control_error": control_raw.get("error") or "",
                    "control_judge_passed": control_judge.get("passed"),
                    # 已标注反馈（含备注），驱动标注按钮区片段两种形态
                    "annotation": ds_repo.annotation_for_run_case(int(row["id"])),
                }
            )
        return deps.templates.TemplateResponse(
            request,
            "run_detail.html",
            {
                "title": f"评测报告 #{run_id}",
                "run_id": run_id,
                "run_status": run["status"],
                "report": report,
                "eval_report": eval_report,
                "regression": regression,
                "ab_delta": ab_delta,
                "errored": errored,
                "pass_rate_display": pass_rate,
                "skill_label": f"{skill_row['name']} v{skill_row['version_no']}",
                "dataset_name": dataset_name or "-",
                "baseline_label": baseline_label,
                "finished_at": run["finished_at"],
                "cases": cases,
            },
        )

    @router.get("/runs/{run_id}/cases/{seq}/repro")
    def case_repro(request: Request, run_id: int, seq: int) -> HTMLResponse:
        """复现详情片段：懒加载渲染 case_snapshot 全字段（htmx 片段，非整页）"""
        row = repo.get_run_case(run_id, seq)
        if row is None:
            raise HTTPException(status_code=404, detail="run case not found")
        snapshot = json.loads(row["case_snapshot"])
        return deps.templates.TemplateResponse(
            request,
            "repro_frag.html",
            {
                "run_id": run_id,
                "seq": seq,
                "case_no": row["case_no"],
                "snapshot": snapshot,
                "snapshot_json": json.dumps(snapshot, ensure_ascii=False, indent=2),
            },
        )

    @router.post("/runs/{run_id}/cases/{seq}/annotate")
    def annotate_case(
        request: Request, run_id: int, seq: int, note: str = Form("")
    ) -> HTMLResponse:
        """行内标注：校验用例属于该 run → 落库 → 返回按钮区片段（htmx 局部刷新）

        重复标注视为更新备注（业务上修正措辞），片段文案「已标注（更新备注）」。
        """
        row = repo.get_run_case(run_id, seq)
        if row is None:
            raise HTTPException(status_code=404, detail="run case not found")
        existing = ds_repo.annotation_for_run_case(int(row["id"]))
        updated = existing is not None
        if updated:
            ds_repo.update_annotation_note(int(existing["id"]), note)
            annotation = ds_repo.get_annotation(int(existing["id"]))
        else:
            ds_repo.add_annotation(int(row["id"]), note)
            annotation = ds_repo.annotation_for_run_case(int(row["id"]))
        return deps.templates.TemplateResponse(
            request,
            "annotations.html",
            {
                "run_id": run_id,
                "seq": seq,
                "annotation": annotation,
                "updated": updated,
            },
        )

    return router
