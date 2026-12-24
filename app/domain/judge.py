"""裁判器：裁判结果模型 + 规则裁判（确定性断言）"""
import json
import logging
import re
from typing import Any

import jsonschema
from pydantic import BaseModel, Field

from app.domain.case import (
    Assertion,
    EvalCase,
    JsonSchemaAssertion,
    KeywordAssertion,
    NumericAssertion,
    RegexAssertion,
)
from app.domain.errors import JudgeError
from app.domain.judge_llm import LLMJudge  # noqa: E402  （文件尾部 CompositeJudge 使用）

logger = logging.getLogger(__name__)


class AssertionResult(BaseModel):
    """单条断言执行明细：归因分析的数据基础"""

    type: str
    passed: bool
    expected: str = ""
    actual: str = ""
    detail: str = ""


class JudgeResult(BaseModel):
    """单条用例的最终裁判结果"""

    case_id: str
    assertions: list[AssertionResult] = Field(default_factory=list)
    rules_passed: bool = True
    llm_score: float | None = None
    llm_reason: str | None = None
    passed: bool = True
    score: float = 1.0
    error: str | None = None
    dimensions: dict[str, bool] = Field(default_factory=dict)


class RuleJudge:
    """规则裁判：JSON Schema / 正则 / 数值 / 关键字

    断言全部执行、结果全收集（不短路），供归因分析。
    """

    def judge(self, case: EvalCase, actual_output: str) -> JudgeResult:
        assertion_results: list[AssertionResult] = []
        dimensions: dict[str, bool] = {}
        for assertion in case.judge_config.assertions:
            try:
                r = self._check(assertion, actual_output)
            except JudgeError as e:
                logger.debug("assertion failed for case %s: %s", case.id, e)
                r = AssertionResult(type=assertion.type.value, passed=False, detail=str(e))
            assertion_results.append(r)
            dimensions[assertion.dimension] = dimensions.get(assertion.dimension, True) and r.passed
        rules_passed = all(r.passed for r in assertion_results)
        return JudgeResult(
            case_id=case.id,
            assertions=assertion_results,
            rules_passed=rules_passed,
            passed=rules_passed,
            score=1.0 if rules_passed else 0.0,
            dimensions=dimensions,
        )

    def _check(self, assertion: Assertion, actual: str) -> AssertionResult:
        if isinstance(assertion, JsonSchemaAssertion):
            return self._check_json_schema(assertion, actual)
        if isinstance(assertion, RegexAssertion):
            return self._check_regex(assertion, actual)
        if isinstance(assertion, NumericAssertion):
            return self._check_numeric(assertion, actual)
        if isinstance(assertion, KeywordAssertion):
            return self._check_keyword(assertion, actual)
        raise JudgeError(f"unsupported assertion: {type(assertion).__name__}")

    def _check_json_schema(self, a: JsonSchemaAssertion, actual: str) -> AssertionResult:
        try:
            data = json.loads(actual)
        except json.JSONDecodeError as e:
            return AssertionResult(
                type=a.type.value, passed=False,
                expected="valid JSON", actual=actual[:100], detail=f"JSON parse error: {e}",
            )
        try:
            jsonschema.validate(instance=data, schema=a.schema)
        except jsonschema.ValidationError as e:
            return AssertionResult(
                type=a.type.value, passed=False,
                expected=json.dumps(a.schema, ensure_ascii=False)[:100],
                actual=actual[:100], detail=str(e)[:200],
            )
        except jsonschema.SchemaError as e:
            # 坏 schema 属于数据集标注错误，按单条断言失败处理，不中断整轮
            return AssertionResult(
                type=a.type.value, passed=False,
                expected=json.dumps(a.schema, ensure_ascii=False)[:100],
                detail=f"schema error: {e}"[:200],
            )
        return AssertionResult(type=a.type.value, passed=True)

    def _check_regex(self, a: RegexAssertion, actual: str) -> AssertionResult:
        try:
            matched = re.search(a.pattern, actual) is not None
        except re.error as e:
            # 坏正则属于数据集标注错误，按单条断言失败处理，不中断整轮
            return AssertionResult(
                type=a.type.value, passed=False,
                expected=a.pattern, detail=f"invalid regex: {e}"[:200],
            )
        passed = matched if a.must_match else not matched
        return AssertionResult(
            type=a.type.value, passed=passed, expected=a.pattern, actual=actual[:100]
        )

    def _check_numeric(self, a: NumericAssertion, actual: str) -> AssertionResult:
        value = self._extract_number(actual, a.path)
        if a.op == "eq":
            if a.expected is None:
                raise JudgeError("numeric eq requires expected")
            passed = abs(value - a.expected) < 1e-9
            return AssertionResult(
                type=a.type.value, passed=passed, expected=str(a.expected), actual=str(value)
            )
        if a.op == "range":
            if a.min_value is None and a.max_value is None:
                raise JudgeError("numeric range requires min_value or max_value")
            lo = a.min_value if a.min_value is not None else float("-inf")
            hi = a.max_value if a.max_value is not None else float("inf")
            passed = lo <= value <= hi
            return AssertionResult(
                type=a.type.value, passed=passed, expected=f"[{lo}, {hi}]", actual=str(value)
            )
        if a.expected is None or a.precision is None:
            raise JudgeError("numeric precision requires expected and precision")
        passed = round(value, a.precision) == round(a.expected, a.precision)
        return AssertionResult(
            type=a.type.value, passed=passed,
            expected=f"{a.expected}@{a.precision}dp", actual=str(value),
        )

    def _extract_number(self, actual: str, path: str) -> float:
        if not path:
            try:
                return float(actual.strip())
            except ValueError as e:
                raise JudgeError(f"output is not a number: {actual[:50]!r}") from e
        try:
            data: Any = json.loads(actual)
        except json.JSONDecodeError as e:
            raise JudgeError(f"output is not JSON but path {path!r} given") from e
        cur = data
        for part in path.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                raise JudgeError(f"path {path!r} not found")
        try:
            return float(cur)
        except (TypeError, ValueError) as e:
            raise JudgeError(f"value at {path!r} is not numeric: {cur!r}") from e

    def _check_keyword(self, a: KeywordAssertion, actual: str) -> AssertionResult:
        if a.mode == "include":
            missing = [k for k in a.keywords if k not in actual]
            return AssertionResult(
                type=a.type.value, passed=not missing,
                expected=f"include {a.keywords}", actual=actual[:100],
                detail=f"missing: {missing}" if missing else "",
            )
        hit = [k for k in a.keywords if k in actual]
        return AssertionResult(
            type=a.type.value, passed=not hit,
            expected=f"exclude {a.keywords}", actual=actual[:100],
            detail=f"found: {hit}" if hit else "",
        )


class CompositeJudge:
    """组合裁判：规则全过才调 LLM 裁判（短路）；异常显式标注不静默"""

    def __init__(self, rule_judge: RuleJudge, llm_judge: "LLMJudge | None" = None) -> None:
        self._rule_judge = rule_judge
        self._llm_judge = llm_judge

    def judge(self, case: EvalCase, actual_output: str) -> JudgeResult:
        result = self._rule_judge.judge(case, actual_output)
        llm_cfg = case.judge_config.llm
        if not (result.rules_passed and self._llm_judge and llm_cfg):
            return result
        try:
            assert self._llm_judge is not None
            score, reason = self._llm_judge.judge(case, actual_output)
        except JudgeError as e:
            logger.warning("llm judge failed for case %s: %s", case.id, e)
            result.passed = False
            result.error = "judge_error"
            result.llm_reason = str(e)
            # LLM 维度显式标记失败：否则全 True 维度与 passed=False 矛盾，误导 Phase 2 归因
            result.dimensions[llm_cfg.dimension] = False
            return result
        result.llm_score = score
        result.llm_reason = reason
        result.passed = score >= case.judge_config.threshold
        result.score = score
        result.dimensions[llm_cfg.dimension] = result.passed
        return result
