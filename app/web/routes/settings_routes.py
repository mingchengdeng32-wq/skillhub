"""系统设置路由：管理密码门 + 网关配置表单 + 连通测试

异常分类映射表（POST /settings/test 的返回文案）：
- 请求成功（2xx 且解析成功）        → "✅ 连接成功（模型响应正常）"
- GatewayError（网关返回非 2xx）     → "❌ 连接失败：网关返回状态 {status}"
- httpx.TimeoutException（超时）    → "❌ 连接失败：网关超时（30 秒无响应）"
- 其他异常（DNS、连接拒绝等）       → "❌ 连接失败：{异常类型}"
"""
import logging
import os

import httpx
from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from itsdangerous import URLSafeSerializer, BadSignature
from pydantic import ValidationError

from app.domain.errors import GatewayError
from app.domain.spec import ModelConfig
from app.web.deps import Deps
from app.web.gateway_http import HttpGateway
from app.web.repos.settings_repo import SettingsRepo
from app.web.services.settings_service import GatewayConfig, SettingsService

logger = logging.getLogger(__name__)

_COOKIE_NAME = "admin"
_COOKIE_SECRET_KEY = "cookie_secret"


def build_router(deps: Deps) -> APIRouter:
    """设置路由工厂：通过 deps 取连接与模板"""
    router = APIRouter()
    repo = SettingsRepo(deps.conn)
    svc = SettingsService(repo)

    def _serializer() -> URLSafeSerializer:
        """签名器：secret 从 settings 表惰性生成并持久化"""
        secret = repo.get(_COOKIE_SECRET_KEY)
        if secret is None:
            secret = os.urandom(32).hex()
            repo.set(_COOKIE_SECRET_KEY, secret)
        return URLSafeSerializer(secret, salt="admin-cookie")

    def _is_admin(request: Request) -> bool:
        """校验 admin cookie 签名值是否为 "1" """
        signed = request.cookies.get(_COOKIE_NAME)
        if not signed:
            return False
        try:
            return _serializer().loads(signed) == "1"
        except BadSignature:
            return False

    def _login_response(request: Request, error: str = "") -> HTMLResponse:
        return deps.templates.TemplateResponse(
            request, "settings_login.html", {"error": error}
        )

    def _settings_response(
        request: Request, values: dict[str, object], error: str = ""
    ) -> HTMLResponse:
        return deps.templates.TemplateResponse(
            request, "settings.html", {"values": values, "error": error}
        )

    def _form_values(
        base_url: str,
        api_key: str,
        model: str,
        judge_model: str,
        temperature: str,
        max_tokens: str,
    ) -> dict[str, str]:
        """表单原始值字典，用于校验失败时回显"""
        return {
            "base_url": base_url,
            "api_key": api_key,
            "model": model,
            "judge_model": judge_model,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }

    @router.get("/settings")
    def settings_page(request: Request) -> HTMLResponse:
        if not svc.password_set():
            # 首次进入：创建管理密码模式（cfg=None 触发模板创建分支）
            return _settings_response(request, {})
        if _is_admin(request):
            return _settings_response(request, svc.load().model_dump())
        return _login_response(request)

    @router.post("/settings/login", response_model=None)
    def login(request: Request, password: str = Form(...)) -> HTMLResponse | RedirectResponse:
        if not svc.verify_password(password):
            return _login_response(request, "密码错误")
        resp = RedirectResponse("/settings", status_code=302)
        resp.set_cookie(_COOKIE_NAME, _serializer().dumps("1"),
                        httponly=True, samesite="lax")
        return resp

    @router.post("/settings/password")
    def set_password(request: Request, password: str = Form(...)) -> RedirectResponse:
        if svc.password_set() and not _is_admin(request):
            # 已设密码且未登录：不允许通过此端点改密
            return RedirectResponse("/settings", status_code=302)
        svc.set_password(password)
        resp = RedirectResponse("/settings", status_code=302)
        resp.set_cookie(_COOKIE_NAME, _serializer().dumps("1"),
                        httponly=True, samesite="lax")
        return resp

    @router.post("/settings", response_model=None)
    def save_settings(
        request: Request,
        base_url: str = Form(""),
        api_key: str = Form(""),
        model: str = Form("qwen-max"),
        judge_model: str = Form("qwen-max"),
        temperature: str = Form("0.0"),
        max_tokens: str = Form("2048"),
    ) -> HTMLResponse | RedirectResponse:
        if not _is_admin(request):
            return RedirectResponse("/settings", status_code=302)
        values = _form_values(base_url, api_key, model, judge_model, temperature, max_tokens)
        try:
            cfg = GatewayConfig(**values)
        except ValidationError as exc:
            # 校验失败：回显原值与首条错误信息
            first = exc.errors()[0]
            msg = f"{first['loc'][0]}: {first['msg']}"
            return _settings_response(request, values, error=msg)
        svc.save(cfg)
        return RedirectResponse("/settings", status_code=302)

    @router.post("/settings/test")
    def test_gateway(request: Request) -> HTMLResponse:
        if not _is_admin(request):
            return HTMLResponse("未登录", status_code=401)
        cfg = svc.load()
        gateway = HttpGateway(cfg.base_url, cfg.api_key)
        config = ModelConfig(model=cfg.model, temperature=cfg.temperature, max_tokens=1)
        try:
            gateway.complete([{"role": "user", "content": "ping"}], config)
        except GatewayError as exc:
            status = str(exc).removeprefix("gateway_http_error:status=")
            message = f"❌ 连接失败：网关返回状态 {status}"
        except httpx.TimeoutException:
            message = "❌ 连接失败：网关超时（30 秒无响应）"
        except Exception as exc:  # 兜底分类：任何未预期异常映射为其类型名
            message = f"❌ 连接失败：{type(exc).__name__}"
            logger.warning("网关连通测试未预期异常", exc_info=True)
        else:
            return HTMLResponse('<span id="test-result">✅ 连接成功（模型响应正常）</span>')
        logger.warning("网关连通测试失败: %s", message)
        return HTMLResponse(f'<span id="test-result">{message}</span>')

    return router
