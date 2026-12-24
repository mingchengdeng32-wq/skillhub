"""评测路由：首页（发起评测）+ 进度轮询片段

首页两个下拉框选 skill 最新版本与数据集，开始按钮 hx-post /eval/start；
进度区外层 div 带 hx-trigger="every 2s" 轮询，GET 片段只换 innerHTML，
完成片段不带轮询属性，轮询自然停止。
"""
from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse

from app.web.deps import Deps
from app.web.repos.dataset_repo import DatasetRepo
from app.web.repos.skill_repo import SkillRepo
from app.web.services.eval_service import AlreadyRunningError, EvalService


def build_router(deps: Deps) -> APIRouter:
    """评测路由工厂：通过 deps 取连接与模板"""
    router = APIRouter()
    svc = EvalService(deps)
    skill_repo = SkillRepo(deps.conn)
    dataset_repo = DatasetRepo(deps.conn)

    @router.get("/")
    def home(request: Request) -> HTMLResponse:
        interrupted = svc.repo.latest_interrupted()
        return deps.templates.TemplateResponse(
            request,
            "home.html",
            {
                "skills": skill_repo.list_skills(),
                "datasets": dataset_repo.list_datasets(),
                "interrupted": interrupted,
            },
        )

    @router.post("/eval/start")
    async def eval_start(
        request: Request,
        skill_version_id: str = Form(""),
        dataset_id: str = Form(""),
    ) -> HTMLResponse:
        """发起评测：成功返回带轮询属性的进度区（含首轮片段）；失败渲染错误片段（200）

        必须为 async：sync 路由会被 FastAPI 丢进线程池执行，
        线程内没有运行中的事件循环，asyncio.create_task 的后台任务永远不会被调度。
        下拉框允许缺省提交（空库时两框皆空）：空值渲染中文提示片段（200），
        不得让 Form(...) 必填校验把 422 裸 JSON 糊进 HTMX 目标区。
        """
        # 空库/未选择：任一为空即提示，不进入服务层
        if not skill_version_id.strip() or not dataset_id.strip():
            return deps.templates.TemplateResponse(
                request, "progress_frag.html",
                {"error": "请先选择 skill 和数据集"},
            )
        try:
            run_id = svc.start_run(int(skill_version_id), int(dataset_id))
        except ValueError:
            # 非数字 id（手改表单）同样回落为选择提示，而非 422/500
            return deps.templates.TemplateResponse(
                request, "progress_frag.html",
                {"error": "请先选择 skill 和数据集"},
            )
        except AlreadyRunningError as e:
            return deps.templates.TemplateResponse(
                request, "progress_frag.html", {"error": str(e)}
            )
        except (ValueError, LookupError) as e:
            return deps.templates.TemplateResponse(
                request, "progress_frag.html", {"error": str(e)}
            )
        return _progress_panel(request, run_id)

    @router.get("/eval/progress/{run_id}")
    def eval_progress(request: Request, run_id: int) -> HTMLResponse:
        """轮询端点：只返回进度片段（无 hx-get，由外层 div 驱动轮询）"""
        try:
            p = svc.progress(run_id)
        except LookupError:
            raise HTTPException(status_code=404, detail="run not found") from None
        if p["status"] == "completed":
            return deps.templates.TemplateResponse(
                request,
                "progress_frag.html",
                {"status": "completed", "run_id": run_id, "summary": svc.run_summary(run_id)},
            )
        percent = int(p["done"] / p["total"] * 100) if p["total"] else 0
        return deps.templates.TemplateResponse(
            request,
            "progress_frag.html",
            {"status": p["status"], "done": p["done"], "total": p["total"], "percent": percent},
        )

    def _progress_panel(request: Request, run_id: int) -> HTMLResponse:
        """进度区整体：外层 div 携带轮询属性，内嵌当前进度片段（POST 首轮立即渲染）"""
        try:
            p = svc.progress(run_id)
        except LookupError:
            raise HTTPException(status_code=404, detail="run not found") from None
        percent = int(p["done"] / p["total"] * 100) if p["total"] else 0
        inner = deps.templates.env.get_template("progress_frag.html").render(
            {"status": p["status"], "done": p["done"], "total": p["total"], "percent": percent}
        )
        body = (
            f'<div id="eval-progress" hx-get="/eval/progress/{run_id}"'
            f' hx-trigger="every 2s" hx-swap="innerHTML">{inner}</div>'
        )
        return HTMLResponse(body)

    return router
