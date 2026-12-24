"""领域层异常体系：按子域细分，由上层统一映射"""
from dataclasses import dataclass


@dataclass(frozen=True)
class FieldError:
    """导入解析时的字段级错误明细"""

    field: str
    message: str
    raw_value: str = ""


class DomainError(Exception):
    """领域异常基类"""


class SkillSpecError(DomainError):
    """SkillSpec 校验失败"""


class SkillImportError(DomainError):
    """skill 文件导入失败，携带字段级错误明细"""

    def __init__(self, field_errors: list[FieldError]) -> None:
        self.field_errors = field_errors
        super().__init__(f"skill import failed: {len(field_errors)} field error(s)")


class GatewayError(DomainError):
    """模型网关调用失败"""


class JudgeError(DomainError):
    """裁判执行失败"""


class ManifestError(DomainError):
    """workflow 清单/结果文件校验失败"""


class ScorerError(DomainError):
    """聚合评分失败"""
