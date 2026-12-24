"""模型网关抽象：domain 层不依赖具体 HTTP 客户端，实现由上层注入"""
from typing import Protocol

from pydantic import BaseModel

from app.domain.spec import ModelConfig


class GatewayResponse(BaseModel):
    text: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0


class ModelGateway(Protocol):
    """OpenAI 兼容 chat completion 的最小抽象"""

    def complete(self, messages: list[dict[str, str]], config: ModelConfig) -> GatewayResponse:
        ...
