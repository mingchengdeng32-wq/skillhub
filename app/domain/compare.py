"""对比：版本回归（vs 基线 run）与 A/B 对照（vs 裸模型组）"""
import logging

from pydantic import BaseModel, Field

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
    skipped_cases: int = 0


def compare_baseline(
    current: list[JudgeResult],
    baseline: list[JudgeResult],
    score_drop_threshold: float = 0.1,
) -> RegressionReport:
    """逐用例对比基线：passed 翻转（基线过现挂）或分数降幅超阈值记回归"""
    base_by_id = {r.case_id: r for r in baseline}
    # 基线有而当前缺失的用例不参与对比，仅计数保证可见性
    skipped = len(set(base_by_id) - {r.case_id for r in current})
    diffs: list[CaseDiff] = []
    for r in current:
        b = base_by_id.get(r.case_id)
        if b is None:
            continue
        # 分数降幅同样按两侧门控分比较：失败侧原始 score（如 judge 出错的 1.0）不参与降幅计算
        base_gated = b.score if b.passed else 0.0
        curr_gated = r.score if r.passed else 0.0
        regression = (b.passed and not r.passed) or (base_gated - curr_gated > score_drop_threshold)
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
    return RegressionReport(diffs=diffs, regression_count=count, ok=count == 0, skipped_cases=skipped)


class ABDelta(BaseModel):
    skill_total: float
    control_total: float
    delta_total: float
    skill_pass_rate: float
    control_pass_rate: float
    delta_pass_rate: float
    # 逐维度 delta：skill 维度分 − control 维度分，正数表示 skill 更优；
    # 维度分取两侧并集，缺失一侧按 0.0 计
    dimension_deltas: dict[str, float] = Field(default_factory=dict)


def compare_control(skill: list[JudgeResult], control: list[JudgeResult]) -> ABDelta:
    """skill 组 vs 裸模型对照组的增益 delta"""

    def stats(results: list[JudgeResult]) -> tuple[float, float]:
        if not results:
            return 0.0, 0.0
        n = len(results)
        # 总分同样按 passed 门控：失败用例计 0 分，与维度聚合、scorer.aggregate 一致
        total = sum(r.score if r.passed else 0.0 for r in results) / n
        rate = sum(1 for r in results if r.passed) / n
        return round(total, 4), round(rate, 4)

    skill_total, skill_rate = stats(skill)
    control_total, control_rate = stats(control)

    # 维度分按 passed 门控均值聚合（与 scorer.aggregate 同一规则：失败用例计 0 分）
    def dim_scores(results: list[JudgeResult]) -> dict[str, float]:
        groups: dict[str, list[float]] = {}
        for r in results:
            for dim in r.dimensions:
                groups.setdefault(dim, []).append(r.score if r.passed else 0.0)
        return {dim: round(sum(v) / len(v), 4) for dim, v in groups.items()}

    skill_dims = dim_scores(skill)
    control_dims = dim_scores(control)
    dimension_deltas = {
        dim: round(skill_dims.get(dim, 0.0) - control_dims.get(dim, 0.0), 4)
        for dim in sorted(set(skill_dims) | set(control_dims))
    }
    return ABDelta(
        skill_total=skill_total,
        control_total=control_total,
        delta_total=round(skill_total - control_total, 4),
        skill_pass_rate=skill_rate,
        control_pass_rate=control_rate,
        delta_pass_rate=round(skill_rate - control_rate, 4),
        dimension_deltas=dimension_deltas,
    )
