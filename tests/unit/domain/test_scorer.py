"""聚合评分的单元测试"""
import pytest

from app.domain.errors import ScorerError
from app.domain.judge import JudgeResult
from app.domain.scorer import aggregate


def _result(case_id: str, passed: bool, score: float, dimensions: dict) -> JudgeResult:
    return JudgeResult(case_id=case_id, passed=passed, score=score, dimensions=dimensions)


def test_aggregate_basic_math():
    results = [
        _result("c1", True, 1.0, {"correctness": True}),
        _result("c2", False, 0.0, {"correctness": False}),
    ]
    report = aggregate("run-1", results)
    assert report.total_cases == 2
    assert report.passed_cases == 1
    assert report.total_score == 0.5
    assert report.pass_rate == 0.5
    assert [(d.name, d.score, d.weight) for d in report.dimension_scores] == [
        ("correctness", 0.5, 1.0)
    ]


def test_aggregate_weights_applied():
    results = [_result("c1", True, 0.8, {"quality": True})]
    report = aggregate("run-1", results, weights={"quality": 2.5})
    assert report.dimension_scores[0].weight == 2.5


def test_case_without_dimensions_only_counts_in_totals():
    results = [
        _result("c1", True, 1.0, {"correctness": True}),
        _result("c2", False, 0.0, {}),
    ]
    report = aggregate("run-1", results)
    assert report.total_score == 0.5
    assert [(d.name, d.score) for d in report.dimension_scores] == [("correctness", 1.0)]


def test_empty_results_raise():
    with pytest.raises(ScorerError, match="no results"):
        aggregate("run-1", [])
