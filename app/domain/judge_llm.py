"""LLM 裁判：规则盖不住的维度按 rubric 打分，输出强制 JSON"""
import json
import logging
import math
import re

from app.domain.case import EvalCase
from app.domain.errors import GatewayError, JudgeError
from app.domain.gateway import ModelGateway
from app.domain.spec import ModelConfig

logger = logging.getLogger(__name__)

DEFAULT_RUBRIC = (
    "你是评测裁判。对比期望输出与实际输出，从完整性、准确性、表述质量打分。"
    '只输出 JSON：{"score": 0到1之间的小数, "reason": "一句话理由"}'
)
_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)


class LLMJudge:
    """LLM 裁判器：网关调用 + JSON 输出解析"""

    def __init__(self, gateway: ModelGateway, config: ModelConfig) -> None:
        self._gateway = gateway
        self._config = config

    def judge(self, case: EvalCase, actual_output: str) -> tuple[float, str]:
        """返回 (score, reason)；网关异常或输出不可解析抛 JudgeError"""
        llm_cfg = case.judge_config.llm
        rubric = llm_cfg.rubric if llm_cfg else DEFAULT_RUBRIC
        model = (llm_cfg.model if llm_cfg else None) or self._config.model
        cfg = self._config.model_copy(update={"model": model})
        messages = [
            {"role": "system", "content": rubric},
            {
                "role": "user",
                "content": (
                    f"输入:\n{case.input_text}\n\n"
                    f"期望输出:\n{case.expected_output}\n\n"
                    f"实际输出:\n{actual_output}"
                ),
            },
        ]
        try:
            resp = self._gateway.complete(messages, cfg)
        except GatewayError as e:
            raise JudgeError(f"gateway error: {e}") from e
        return self._parse(resp.text)

    def _parse(self, text: str) -> tuple[float, str]:
        candidate = text.strip()
        data: dict | None = None
        try:
            data = json.loads(candidate)
        except json.JSONDecodeError:
            match = _JSON_BLOCK_RE.search(candidate)
            if match:
                try:
                    data = json.loads(match.group(0))
                except json.JSONDecodeError:
                    data = None
        if not isinstance(data, dict):
            raise JudgeError(f"unparseable judge output: {text[:100]!r}")
        try:
            score = float(data["score"])
            reason = str(data.get("reason", ""))
        except (KeyError, TypeError, ValueError) as e:
            raise JudgeError(f"judge output missing fields: {text[:100]!r}") from e
        # json.loads 接受 NaN/Infinity；非有限分值必须拒绝，否则会污染下游聚合
        if not math.isfinite(score):
            raise JudgeError(f"non-finite score in judge output: {text[:100]!r}")
        return min(max(score, 0.0), 1.0), reason
