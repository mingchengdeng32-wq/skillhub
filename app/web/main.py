"""FastAPI 应用工厂：装配路由、模板、启动钩子"""
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.web import db
from app.web.deps import Deps


def create_app(db_path: Path | None = None) -> FastAPI:
    """创建应用：建库建表、恢复中断任务、挂载静态资源与各路由"""
    app = FastAPI(title="SkillHub 评测平台")
    deps = Deps(db.connect(db_path))
    db.init_schema(deps.conn)
    db.recover_interrupted(deps.conn)
    app.state.deps = deps
    app.mount("/static", StaticFiles(directory="app/web/static"), name="static")
    from app.web.routes import (compare_routes, dataset_routes, eval_routes,
                                report_routes, settings_routes, skill_routes)
    for m in (settings_routes, skill_routes, dataset_routes, eval_routes, report_routes, compare_routes):
        app.include_router(m.build_router(deps))
    return app


app = create_app()
