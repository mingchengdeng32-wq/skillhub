"""版本回归与 A/B 对照的单元测试"""
from app.domain.compare import compare_baseline, compare_control
from app.domain.judge import JudgeResult


def _r(case_id: str, passed: bool, score: float) -> JudgeResult:
    return JudgeResult(case_id=case_id, passed=passed, score=score, rules_passed=passed)


def test_baseline_no_regression():
    current = [_r("c1", True, 1.0), _r("c2", False, 0.0)]
    report = compare_baseline(current, list(current))
    assert report.ok and report.regression_count == 0
    assert len(report.diffs) == 2


def test_baseline_detects_passed_flip():
    baseline = [_r("c1", True, 1.0)]
    current = [_r("c1", False, 0.0)]
    report = compare_baseline(current, baseline)
    assert not report.ok and report.diffs[0].regression


def test_baseline_detects_score_drop_beyond_threshold():
    baseline = [_r("c1", True, 0.9)]
    current = [_r("c1", True, 0.75)]  # 降幅 0.15 > 默认阈值 0.1，仍通过但劣化
    report = compare_baseline(current, baseline)
    assert not report.ok
    assert report.diffs[0].current_passed  # 未翻转，纯分数劣化


def test_baseline_ignores_unknown_case_ids():
    baseline = [_r("c1", True, 1.0)]
    current = [_r("c1", True, 1.0), _r("new", False, 0.0)]
    report = compare_baseline(current, baseline)
    assert len(report.diffs) == 1


def test_control_delta_math():
    skill = [_r("c1", True, 1.0), _r("c2", False, 0.0)]
    control = [_r("c1", False, 0.0), _r("c2", False, 0.0)]
    delta = compare_control(skill, control)
    assert delta.skill_total == 0.5 and delta.control_total == 0.0
    assert delta.delta_total == 0.5
    assert delta.skill_pass_rate == 0.5 and delta.control_pass_rate == 0.0
    assert delta.delta_pass_rate == 0.5


def test_control_empty_lists_are_zero():
    delta = compare_control([], [])
    assert delta.skill_total == 0.0 and delta.delta_total == 0.0


def test_control_dimension_deltas_union_with_missing_side():
    # 维度分按 passed 门控均值聚合；缺失维度按 0.0 计
    skill = [
        _r("c1", True, 0.8).model_copy(update={"dimensions": {"correctness": True}}),
        _r("c2", True, 0.6).model_copy(update={"dimensions": {"format": True}}),
    ]
    control = [_r("c3", True, 0.5).model_copy(update={"dimensions": {"correctness": True}})]
    delta = compare_control(skill, control)
    assert delta.dimension_deltas == {"correctness": 0.3, "format": 0.6}


def test_baseline_counts_skipped_cases():
    baseline = [_r("c1", True, 1.0), _r("c_old", True, 1.0)]
    current = [_r("c1", True, 1.0)]
    report = compare_baseline(current, baseline)
    assert report.skipped_cases == 1
    assert [d.case_id for d in report.diffs] == ["c1"]


def test_control_negative_uplift():
    skill = [_r("c1", True, 0.3)]
    control = [_r("c1", True, 0.9)]
    delta = compare_control(skill, control)
    assert delta.delta_total < 0


def test_baseline_improvement_is_not_regression():
    baseline = [_r("c1", False, 0.2)]
    current = [_r("c1", True, 0.9)]
    report = compare_baseline(current, baseline)
    assert report.ok
    assert not report.diffs[0].regression
