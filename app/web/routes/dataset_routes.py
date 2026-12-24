"""路由占位骨架（T2-T8 填充实现），统一入口 build_router(deps)"""
from fastapi import APIRouter, Request

from app.web.deps import Deps


def build_router(deps: Deps) -> APIRouter:
    """占位路由：GET /datasets（T3 填充实现）"""
    router = APIRouter()

    @router.get("/datasets")
    def datasets_page(request: Request):
        return deps.templates.TemplateResponse(
            request, "base.html", context={"title": "数据集", "body": "Phase 2 施工中"})

    return router
