"""路由占位骨架（T2-T8 填充实现），统一入口 build_router(deps)"""
from fastapi import APIRouter, Request

from app.web.deps import Deps


def build_router(deps: Deps) -> APIRouter:
    """占位路由：GET / 渲染首页（T4-T6 填充评测与报告）"""
    router = APIRouter()

    @router.get("/")
    def index_page(request: Request):
        return deps.templates.TemplateResponse(request, "index.html")

    return router
