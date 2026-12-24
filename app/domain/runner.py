"""双轨执行器：prompt 类平台内重放 + 裸模型对照组"""
import logging
from typing import Protocol

from pydantic import BaseModel

from app.domain.case import EvalCase
from app.domain.errors import GatewayError, SkillSpecError
from app.domain.gateway import ModelGateway
from app.domain.spec import ModelConfig, SkillSpec, SkillType, fill_template

logger = logging.getLogger(__name__)


class CaseExecution(BaseModel):
    """单用例执行结果（裁判器的输入）"""

    case_id: str
    actual_output: str = ""
    error: str | None = None
    latency_ms: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0


class Runner(Protocol):
    def execute(self, spec: SkillSpec | None, case: EvalCase, cfg: ModelConfig) -> CaseExecution:
        ...


def _call_gateway(
    gateway: ModelGateway, case_id: str, messages: list[dict[str, str]], cfg: ModelConfig
) -> CaseExecution:
    """统一网关调用：异常记 error，不抛出"""
    try:
        resp = gateway.complete(messages, cfg)
    except GatewayError as e:
        logger.warning("gateway call failed for case %s: %s", case_id, e)
        return CaseExecution(case_id=case_id, error=f"gateway_error:{e}")
    return CaseExecution(
        case_id=case_id,
        actual_output=resp.text,
        latency_ms=resp.latency_ms,
        prompt_tokens=resp.prompt_tokens,
        completion_tokens=resp.completion_tokens,
    )


class LocalReplayRunner:
    """prompt 类 skill 的平台内重放：变量填充 → 调网关 → 收输出"""

    def __init__(self, gateway: ModelGateway) -> None:
        self._gateway = gateway

    def execute(self, spec: SkillSpec | None, case: EvalCase, cfg: ModelConfig) -> CaseExecution:
        if spec is None:
            return CaseExecution(case_id=case.id, error="spec_required")
        # Phase 1 仅支持 prompt 类平台内重放，workflow 走清单导出轨道，须显式拒绝
        if spec.skill_type != SkillType.PROMPT:
            return CaseExecution(
                case_id=case.id, error=f"unsupported_skill_type:{spec.skill_type.value}"
            )
        try:
            prompt = self._fill(spec, case)
        except SkillSpecError as e:
            logger.warning("case %s variable fill failed: %s", case.id, e)
            return CaseExecution(case_id=case.id, error=str(e))
        return _call_gateway(self._gateway, case.id, [{"role": "user", "content": prompt}], cfg)

    def _fill(self, spec: SkillSpec, case: EvalCase) -> str:
        values = dict(case.context)
        for var in spec.variables:
            if var.name in values:
                continue
            if var.required:
                raise SkillSpecError(f"missing_variable:{var.name}")
            if var.default is not None:
                values[var.name] = var.default
        return fill_template(spec.prompt_template or "", values)


class ControlRunner:
    """对照组执行器：裸模型直问（忽略 spec 与 context）"""

    def __init__(self, gateway: ModelGateway) -> None:
        self._gateway = gateway

    def execute(self, spec: SkillSpec | None, case: EvalCase, cfg: ModelConfig) -> CaseExecution:
        return _call_gateway(
            self._gateway, case.id, [{"role": "user", "content": case.input_text}], cfg
        )
