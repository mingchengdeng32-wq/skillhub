"""聚合评分：总分、通过率、维度分（各保留 4 位小数）

聚合按 passed 门控，失败用例（含裁判出错）计 0 分但保留在分母中：
JudgeResult 在裁判出错路径上 passed=False 而 score 仍为 1.0，
若直接取 score 均值会把失败用例算成满分。
"""
import logging

from pydantic import BaseModel

from app.domain.errors import ScorerError
from app.domain.judge import JudgeResult

logger = logging.getLogger(__name__)


class DimensionScore(BaseModel):
    name: str
    score: float
    weight: float


class EvalReport(BaseModel):
    """一次评测 Run 的聚合报告（domain 产物，上层可再物化落库）"""

    run_id: str
    total_score: float
    pass_rate: float
    dimension_scores: list[DimensionScore]
    total_cases: int
    passed_cases: int


def aggregate(
    run_id: str, results: list[JudgeResult], weights: dict[str, float] | None = None
) -> EvalReport:
    if not results:
        raise ScorerError("no results to aggregate")
    total = len(results)
    passed = sum(1 for r in results if r.passed)
    total_score = sum(r.score if r.passed else 0.0 for r in results) / total

    dim_groups: dict[str, list[float]] = {}
    for r in results:
        for dim in r.dimensions:
            dim_groups.setdefault(dim, []).append(r.score if r.passed else 0.0)
    dim_scores = [
        DimensionScore(
            name=dim,
            score=round(sum(scores) / len(scores), 4),
            weight=(weights or {}).get(dim, 1.0),
        )
        for dim, scores in sorted(dim_groups.items())
    ]
    return EvalReport(
        run_id=run_id,
        total_score=round(total_score, 4),
        pass_rate=round(passed / total, 4),
        dimension_scores=dim_scores,
        total_cases=total,
        passed_cases=passed,
    )
