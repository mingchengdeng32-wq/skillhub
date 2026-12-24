"""路由占位骨架（T2-T8 填充实现），统一入口 build_router(deps)"""
from fastapi import APIRouter, Request

from app.web.deps import Deps


def build_router(deps: Deps) -> APIRouter:
    """占位路由：GET /skills（T2 填充实现）"""
    router = APIRouter()

    @router.get("/skills")
    def skills_page(request: Request):
        return deps.templates.TemplateResponse(
            request, "base.html", context={"title": "Skill 库", "body": "Phase 2 施工中"})

    return router
