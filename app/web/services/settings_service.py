"""系统设置业务层：网关配置读写与管理密码"""
import logging

from pydantic import BaseModel

from app.web import password
from app.web.repos.settings_repo import SettingsRepo

logger = logging.getLogger(__name__)


class GatewayConfig(BaseModel):
    """网关配置表单模型，字段与 settings 表键一一对应"""

    base_url: str = ""
    api_key: str = ""
    model: str = "qwen-max"
    judge_model: str = "qwen-max"
    temperature: float = 0.0
    max_tokens: int = 2048


# 网关配置在 settings 表中的键映射
_KEYS = {
    "base_url": "gateway_base_url",
    "api_key": "gateway_api_key",
    "model": "default_model",
    "judge_model": "judge_model",
    "temperature": "temperature",
    "max_tokens": "max_tokens",
}
KEYS = tuple(_KEYS.values())
_PASSWORD_KEY = "admin_password_hash"


class SettingsService:
    """设置读写与密码校验，配置被手工改坏时回退缺省值不崩溃"""

    def __init__(self, repo: SettingsRepo) -> None:
        self.repo = repo

    def load(self) -> GatewayConfig:
        """逐项读取，缺失或数值解析失败时使用缺省值"""
        values: dict[str, object] = {}
        for field, key in _KEYS.items():
            raw = self.repo.get(key)
            if raw is None:
                continue
            if field == "temperature":
                try:
                    values[field] = float(raw)
                except ValueError:
                    logger.warning("设置项 %s 值非法，使用缺省: %r", key, raw)
            elif field == "max_tokens":
                try:
                    values[field] = int(raw)
                except ValueError:
                    logger.warning("设置项 %s 值非法，使用缺省: %r", key, raw)
            else:
                values[field] = raw
        return GatewayConfig(**values)

    def save(self, cfg: GatewayConfig) -> None:
        """逐项持久化配置"""
        for field, key in _KEYS.items():
            value = getattr(cfg, field)
            self.repo.set(key, str(value))

    def password_set(self) -> bool:
        """是否已创建管理密码"""
        return self.repo.get(_PASSWORD_KEY) is not None

    def set_password(self, raw: str) -> None:
        """散列并保存管理密码"""
        self.repo.set(_PASSWORD_KEY, password.hash_password(raw))

    def verify_password(self, raw: str) -> bool:
        """校验管理密码，未设置时返回 False"""
        stored = self.repo.get(_PASSWORD_KEY)
        if stored is None:
            return False
        return password.verify(raw, stored)
