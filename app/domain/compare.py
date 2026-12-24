"""对比：版本回归（vs 基线 run）与 A/B 对照（vs 裸模型组）"""
import logging

from pydantic import BaseModel

from app.domain.judge import JudgeResult

logger = logging.getLogger(__name__)


class CaseDiff(BaseModel):
    case_id: str
    baseline_passed: bool
    current_passed: bool
    baseline_score: float
    current_score: float
    regression: bool


class RegressionReport(BaseModel):
    diffs: list[CaseDiff]
    regression_count: int
    ok: bool


def compare_baseline(
    current: list[JudgeResult],
    baseline: list[JudgeResult],
    score_drop_threshold: float = 0.1,
) -> RegressionReport:
    """逐用例对比基线：passed 翻转（基线过现挂）或分数降幅超阈值记回归"""
    base_by_id = {r.case_id: r for r in baseline}
    diffs: list[CaseDiff] = []
    for r in current:
        b = base_by_id.get(r.case_id)
        if b is None:
            continue
        regression = (b.passed and not r.passed) or (b.score - r.score > score_drop_threshold)
        diffs.append(
            CaseDiff(
                case_id=r.case_id,
                baseline_passed=b.passed,
                current_passed=r.passed,
                baseline_score=b.score,
                current_score=r.score,
                regression=regression,
            )
        )
    count = sum(1 for d in diffs if d.regression)
    return RegressionReport(diffs=diffs, regression_count=count, ok=count == 0)


class ABDelta(BaseModel):
    skill_total: float
    control_total: float
    delta_total: float
    skill_pass_rate: float
    control_pass_rate: float
    delta_pass_rate: float


def compare_control(skill: list[JudgeResult], control: list[JudgeResult]) -> ABDelta:
    """skill 组 vs 裸模型对照组的增益 delta"""

    def stats(results: list[JudgeResult]) -> tuple[float, float]:
        if not results:
            return 0.0, 0.0
        n = len(results)
        total = sum(r.score for r in results) / n
        rate = sum(1 for r in results if r.passed) / n
        return round(total, 4), round(rate, 4)

    skill_total, skill_rate = stats(skill)
    control_total, control_rate = stats(control)
    return ABDelta(
        skill_total=skill_total,
        control_total=control_total,
        delta_total=round(skill_total - control_total, 4),
        skill_pass_rate=skill_rate,
        control_pass_rate=control_rate,
        delta_pass_rate=round(skill_rate - control_rate, 4),
    )
