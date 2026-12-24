"""测试共享夹具"""
import pytest

from app.domain.gateway import GatewayResponse


class FakeGateway:
    """按 responder 回调生成响应的伪网关，并记录调用"""

    def __init__(self, responder) -> None:
        self._responder = responder
        self.calls: list[list[dict[str, str]]] = []

    def complete(self, messages, config):
        self.calls.append(messages)
        text = self._responder(messages, config)
        return GatewayResponse(text=text, prompt_tokens=1, completion_tokens=1, latency_ms=1)


@pytest.fixture
def fake_gateway_factory():
    return FakeGateway
