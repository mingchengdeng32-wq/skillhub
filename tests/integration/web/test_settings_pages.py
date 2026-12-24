import pytest
from fastapi.testclient import TestClient

from app.domain.gateway import GatewayResponse
from app.web.main import create_app


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path / "test.db")
    return TestClient(app)


def test_settings_full_flow(client):
    # 未设密码：显示创建密码模式
    resp = client.get("/settings")
    assert resp.status_code == 200
    assert "创建管理密码" in resp.text

    # 创建密码后自动登录
    resp = client.post("/settings/password", data={"password": "pw-123"}, follow_redirects=False)
    assert resp.status_code == 302 and resp.headers["location"] == "/settings"

    # 已登录：显示配置表单
    resp = client.get("/settings")
    assert "网关配置" in resp.text

    # 保存配置并回显
    form = {
        "base_url": "https://gw.internal/v1",
        "api_key": "k",
        "model": "qwen2-72b",
        "judge_model": "qwen-max",
        "temperature": "0.1",
        "max_tokens": "1024",
    }
    resp = client.post("/settings", data=form, follow_redirects=False)
    assert resp.status_code == 302
    resp = client.get("/settings")
    assert "qwen2-72b" in resp.text and "https://gw.internal/v1" in resp.text


def test_login_wrong_password_stays_on_login_page(client):
    client.post("/settings/password", data={"password": "pw-123"})
    # 换一个无 cookie 的客户端模拟未登录
    anon = TestClient(client.app)
    resp = anon.post("/settings/login", data={"password": "wrong"})
    assert resp.status_code == 200 and "密码错误" in resp.text
    resp = anon.get("/settings")
    assert "密码" in resp.text and "网关配置" not in resp.text


def test_login_sets_hardened_cookie_flags(client):
    """登录 cookie 必须带 HttpOnly + SameSite=Lax，防 XSS 窃取与会话跨站携带"""
    client.post("/settings/password", data={"password": "pw-123"})
    anon = TestClient(client.app)
    resp = anon.post("/settings/login", data={"password": "pw-123"},
                     follow_redirects=False)
    assert resp.status_code == 302
    set_cookie = resp.headers["set-cookie"].lower()
    assert "httponly" in set_cookie
    assert "samesite=lax" in set_cookie
    # cookie 生效：携带后已登录页正常渲染
    assert anon.get("/settings").status_code == 200
    assert "网关配置" in anon.get("/settings").text


def test_connectivity_test_success(client, monkeypatch):
    from app.web.gateway_http import HttpGateway

    def fake_complete(self, messages, config):
        return GatewayResponse(text="ok")

    monkeypatch.setattr(HttpGateway, "complete", fake_complete)
    client.post("/settings/password", data={"password": "pw-123"})
    resp = client.post("/settings/test")
    assert resp.status_code == 200 and "连接成功" in resp.text
