"""Skill 库路由：列表、上传预览、确认入库、版本详情、版本 diff

上传暂存方案：确认前原始 bytes 保存在服务端内存字典（模块级 _UPLOAD_STAGING，
token=uuid4 hex，10 分钟过期）。取舍：进程内存储意味着单机部署、重启即丢、
多进程不共享——本平台定位为单机内网工具，可接受；若要水平扩展需换 Redis 等
外部暂存，见设计文档风险表。
"""
import logging
import time
import uuid

from fastapi import APIRouter, Form, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse

from app.domain.spec import SkillSpec
from app.web.deps import Deps
from app.web.repos.skill_repo import SkillRepo
from app.web.services.skill_service import SkillService

logger = logging.getLogger(__name__)

# 模块级上传暂存：token -> (raw bytes, 写入时间戳)；10 分钟过期，进程内有效
_UPLOAD_STAGING: dict[str, tuple[bytes, float]] = {}
_STAGING_TTL_SECONDS = 600


def _stage_upload(raw: bytes) -> str:
    """原始上传内容入暂存，返回 token；顺带清理过期条目"""
    now = time.time()
    expired = [t for t, (_, ts) in _UPLOAD_STAGING.items() if now - ts > _STAGING_TTL_SECONDS]
    for t in expired:
        del _UPLOAD_STAGING[t]
    token = uuid.uuid4().hex
    _UPLOAD_STAGING[token] = (raw, now)
    return token


def _take_upload(token: str) -> bytes | None:
    """按 token 取回原始内容；不存在或已过期返回 None"""
    item = _UPLOAD_STAGING.pop(token, None)  # 一次性使用，避免重复确认
    if item is None:
        return None
    raw, ts = item
    if time.time() - ts > _STAGING_TTL_SECONDS:
        return None
    return raw


def build_router(deps: Deps) -> APIRouter:
    """Skill 库路由工厂：通过 deps 取连接与模板"""
    router = APIRouter()
    repo = SkillRepo(deps.conn)
    svc = SkillService(repo)

    @router.get("/skills")
    def skills_page(request: Request) -> HTMLResponse:
        rows = repo.list_skills()
        return deps.templates.TemplateResponse(
            request, "skills.html", {"skills": rows}
        )

    @router.post("/skills/upload")
    async def upload(request: Request, file: UploadFile) -> HTMLResponse:
        raw = await file.read()
        preview = svc.preview(raw)
        if preview.errors:
            # 解析失败：展示错误列表与重新上传入口，不抛 500
            logger.info("skill upload rejected: %s", preview.errors)
            return deps.templates.TemplateResponse(
                request, "skill_upload.html",
                {"preview": preview, "filename": file.filename or "", "token": ""},
            )
        token = _stage_upload(raw)
        return deps.templates.TemplateResponse(
            request, "skill_upload.html",
            {"preview": preview, "filename": file.filename or "", "token": token},
        )

    @router.post("/skills/confirm", response_model=None)
    def confirm(request: Request, token: str = Form(...)) -> HTMLResponse | RedirectResponse:
        raw = _take_upload(token)
        if raw is None:
            return deps.templates.TemplateResponse(
                request, "skill_upload.html",
                {"preview": None, "filename": "", "token": "",
                 "expired": "上传已过期，请重新上传文件"},
            )
        preview = svc.preview(raw)  # 确认前再预览一次，防止暂存内容被篡改
        try:
            version_id = svc.confirm_import(preview)
        except ValueError as exc:
            logger.warning("skill confirm failed: %s", exc)
            return deps.templates.TemplateResponse(
                request, "skill_upload.html",
                {"preview": preview, "filename": "", "token": ""},
            )
        return RedirectResponse(f"/skills/{version_id}", status_code=302)

    @router.get("/skills/diff")
    def diff_page(
        request: Request,
        a: int = Query(...), b: int = Query(...),
    ) -> HTMLResponse:
        changes = svc.diff_versions(a, b)
        row_a, row_b = repo.get_version(a), repo.get_version(b)
        versions = repo.versions_of(int(row_b["skill_id"]))
        return deps.templates.TemplateResponse(
            request, "skill_detail.html",
            {"version": row_b, "spec": None, "versions": versions, "current_id": b,
             "changes": changes, "other_id": a, "other_no": row_a["version_no"]},
        )

    @router.get("/skills/{vid}")
    def skill_detail(request: Request, vid: int) -> HTMLResponse:
        version = repo.get_version(vid)
        spec = SkillSpec.model_validate_json(version["spec_snapshot"])
        versions = repo.versions_of(int(version["skill_id"]))
        return deps.templates.TemplateResponse(
            request, "skill_detail.html",
            {"version": version, "spec": spec, "versions": versions, "current_id": vid,
             "changes": None, "other_id": None, "other_no": None},
        )

    return router
