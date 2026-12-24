"""workflow 清单与结果文件的单元测试"""
import pytest

from app.domain.case import EvalCase
from app.domain.errors import ManifestError
from app.domain.manifest import build_manifest, parse_result_file


def _cases() -> list[EvalCase]:
    return [
        EvalCase(id="c1", input_text="问题一", context={"doc": "A"}),
        EvalCase(id="c2", input_text="问题二", context={}),
    ]


def test_build_manifest_csv_roundtrip():
    content = build_manifest("run-1", _cases())
    rows = content.strip().splitlines()
    assert rows[0] == "run_id,case_id,input_text,context_json"
    assert len(rows) == 3
    assert rows[1].startswith("run-1,c1,问题一,")


def test_parse_result_file_ok():
    content = "run_id,case_id,actual_output\nrun-1,c1,结果一\nrun-1,c2,结果二\n"
    results = parse_result_file(content, "run-1", {"c1", "c2"})
    assert [r.case_id for r in results] == ["c1", "c2"]
    assert results[0].actual_output == "结果一"


def test_parse_rejects_wrong_run_id():
    content = "run_id,case_id,actual_output\nrun-2,c1,结果\n"
    with pytest.raises(ManifestError, match="run_id mismatch"):
        parse_result_file(content, "run-1", {"c1"})


def test_parse_rejects_unknown_case_ids():
    content = "run_id,case_id,actual_output\nrun-1,ghost,结果\n"
    with pytest.raises(ManifestError, match="unknown case_ids"):
        parse_result_file(content, "run-1", {"c1"})


def test_parse_rejects_missing_columns():
    with pytest.raises(ManifestError, match="missing columns"):
        parse_result_file("run_id,case_id\nrun-1,c1\n", "run-1")


def test_parse_rejects_empty_file():
    with pytest.raises(ManifestError, match="empty"):
        parse_result_file("", "run-1")
