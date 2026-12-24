"""OpenAI 兼容 HTTP 网关客户端

OpenAI Chat Completions 协议兼容：内网网关只需同样实现
/chat/completions 端点（同样的请求体与响应结构）即可接入本平台。
"""
import logging
import time

import httpx

from app.domain.errors import GatewayError
from app.domain.gateway import GatewayResponse
from app.domain.spec import ModelConfig

logger = logging.getLogger(__name__)


class HttpGateway:
    """通过 HTTP 调用 OpenAI 兼容网关的 ModelGateway 实现"""

    def __init__(self, base_url: str, api_key: str, timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout

    def complete(self, messages: list[dict[str, str]], config: ModelConfig) -> GatewayResponse:
        """发起 chat completion 请求并解析响应；非 2xx 抛 GatewayError"""
        started = time.perf_counter()
        resp = httpx.post(
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "model": config.model,
                "messages": messages,
                "temperature": config.temperature,
                "max_tokens": config.max_tokens,
            },
            timeout=self.timeout,
        )
        latency_ms = int((time.perf_counter() - started) * 1000)
        if resp.status_code < 200 or resp.status_code >= 300:
            raise GatewayError(f"gateway_http_error:status={resp.status_code}")
        data = resp.json()
        # 响应缺 choices/usage 时按空结果兜底，不抛异常
        choices = data.get("choices") or []
        text = ""
        if choices:
            text = (choices[0].get("message") or {}).get("content") or ""
        usage = data.get("usage") or {}
        return GatewayResponse(
            text=text,
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
            latency_ms=latency_ms,
        )
