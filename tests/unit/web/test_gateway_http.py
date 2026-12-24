import json

import httpx
import pytest

from app.domain.errors import GatewayError
from app.domain.spec import ModelConfig
from app.web.gateway_http import HttpGateway


def _ok_handler(request: httpx.Request) -> httpx.Response:
    assert request.url.path.endswith("/chat/completions")
    assert request.headers["authorization"] == "Bearer test-key"
    body = json.loads(request.content)
    assert body["model"] == "m" and body["max_tokens"] == 16
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": "42"}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 2},
        },
    )


def test_complete_parses_openai_compatible(monkeypatch):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, **kw: _ok_handler(
            httpx.Request(
                "POST", url, headers=kw.get("headers"),
                content=__import__("json").dumps(kw["json"]).encode(),
            )
        ),
    )
    gw = HttpGateway("https://gw/v1", "test-key")
    resp = gw.complete([{"role": "user", "content": "hi"}], ModelConfig(model="m", max_tokens=16))
    assert resp.text == "42" and resp.prompt_tokens == 10 and resp.completion_tokens == 2 and resp.latency_ms >= 0


def test_http_error_raises_gateway_error(monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda url, **kw: httpx.Response(500, text="boom"))
    gw = HttpGateway("https://gw/v1", "k")
    with pytest.raises(GatewayError, match="gateway_http_error"):
        gw.complete([{"role": "user", "content": "hi"}], ModelConfig(model="m"))
