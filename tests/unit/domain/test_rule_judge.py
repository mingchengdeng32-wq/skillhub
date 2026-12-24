"""规则裁判的单元测试：断言矩阵 + 结果全收集"""
from app.domain.case import (
    EvalCase,
    JudgeConfig,
    JsonSchemaAssertion,
    KeywordAssertion,
    NumericAssertion,
    RegexAssertion,
)
from app.domain.judge import RuleJudge


def _case(*assertions, expected: str = "") -> EvalCase:
    return EvalCase(
        id="c1",
        input_text="t",
        expected_output=expected,
        judge_config=JudgeConfig(assertions=list(assertions)),
    )


def test_numeric_eq_pass_and_fail():
    judge = RuleJudge()
    ok = judge.judge(_case(NumericAssertion(op="eq", expected=8)), "8")
    assert ok.rules_passed and ok.score == 1.0
    bad = judge.judge(_case(NumericAssertion(op="eq", expected=8)), "8.01")
    assert not bad.rules_passed and bad.score == 0.0


def test_numeric_precision_ignores_float_noise():
    judge = RuleJudge()
    r = judge.judge(_case(NumericAssertion(op="precision", expected=100.0, precision=2)), "100.004")
    assert r.rules_passed


def test_numeric_range():
    judge = RuleJudge()
    case = _case(NumericAssertion(op="range", min_value=0, max_value=100))
    assert judge.judge(case, "55").rules_passed
    assert not judge.judge(case, "101").rules_passed


def test_numeric_path_extraction_from_json():
    judge = RuleJudge()
    case = _case(NumericAssertion(op="eq", path="data.total", expected=42))
    assert judge.judge(case, '{"data": {"total": 42}}').rules_passed
    missing = judge.judge(case, '{"data": {}}')
    assert not missing.rules_passed
    assert "path" in missing.assertions[0].detail


def test_numeric_non_number_output_fails_assertion():
    judge = RuleJudge()
    r = judge.judge(_case(NumericAssertion(op="eq", expected=1)), "abc")
    assert not r.rules_passed
    assert "not a number" in r.assertions[0].detail


def test_regex_must_match_and_must_not_match():
    judge = RuleJudge()
    must = _case(RegexAssertion(pattern="\\d+"))
    assert judge.judge(must, "答案 42").rules_passed
    assert not judge.judge(must, "无数字").rules_passed
    must_not = _case(RegexAssertion(pattern="错误", must_match=False))
    assert judge.judge(must_not, "正常输出").rules_passed
    assert not judge.judge(must_not, "发生错误").rules_passed


def test_keyword_include_and_exclude():
    judge = RuleJudge()
    inc = _case(KeywordAssertion(keywords=["合规", "通过"], mode="include"))
    assert judge.judge(inc, "审核合规，予以通过").rules_passed
    r = judge.judge(inc, "审核合规")
    assert not r.rules_passed and "通过" in r.assertions[0].detail
    exc = _case(KeywordAssertion(keywords=["违规"], mode="exclude"))
    assert judge.judge(exc, "没有问题").rules_passed
    assert not judge.judge(exc, "存在违规项").rules_passed


def test_json_schema_assertion():
    judge = RuleJudge()
    case = _case(JsonSchemaAssertion(schema={"type": "object", "required": ["total"]}))
    assert judge.judge(case, '{"total": 1}').rules_passed
    assert not judge.judge(case, '{"other": 1}').rules_passed
    not_json = judge.judge(case, "not json")
    assert not not_json.rules_passed
    assert "JSON" in not_json.assertions[0].detail


def test_results_all_collected_no_short_circuit():
    judge = RuleJudge()
    case = _case(
        NumericAssertion(op="eq", expected=1),
        KeywordAssertion(keywords=["must"], mode="include"),
    )
    r = judge.judge(case, "2")
    assert len(r.assertions) == 2
    assert not r.assertions[0].passed
    assert not r.assertions[1].passed


def test_invalid_json_schema_fails_assertion_not_case():
    # 坏 schema 属于数据集标注错误：按单条断言失败处理，同 case 其余断言照常收集（不短路）
    judge = RuleJudge()
    case = _case(
        JsonSchemaAssertion(schema={"type": "not-a-real-type"}),
        KeywordAssertion(keywords=["ok"], mode="include"),
    )
    r = judge.judge(case, '{"ok": true}')
    assert len(r.assertions) == 2
    assert not r.assertions[0].passed
    assert "schema" in r.assertions[0].detail.lower()
    assert r.assertions[1].passed  # 不短路，其余断言照常执行


def test_invalid_regex_fails_assertion_not_case():
    # 坏正则属于数据集标注错误：按单条断言失败处理，同 case 其余断言照常收集（不短路）
    judge = RuleJudge()
    case = _case(
        RegexAssertion(pattern="[unclosed"),
        KeywordAssertion(keywords=["ok"], mode="include"),
    )
    r = judge.judge(case, "输出包含 ok")
    assert len(r.assertions) == 2
    assert not r.assertions[0].passed
    assert "regex" in r.assertions[0].detail.lower()
    assert r.assertions[1].passed  # 不短路，其余断言照常执行


def test_empty_assertions_vacuous_pass():
    r = RuleJudge().judge(_case(), "anything")
    assert r.rules_passed and r.score == 1.0 and r.dimensions == {}


def test_dimensions_tracked_per_assertion():
    judge = RuleJudge()
    case = _case(
        NumericAssertion(op="eq", expected=1),
        JsonSchemaAssertion(schema={"type": "string"}),
    )
    r = judge.judge(case, '"text"')
    assert r.dimensions == {"correctness": False, "format": True}
