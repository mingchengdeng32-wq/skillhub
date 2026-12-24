"""workflow 双轨：待执行清单生成 + 结果文件解析校验"""
import csv
import io
import json
import logging

from pydantic import BaseModel

from app.domain.case import EvalCase
from app.domain.errors import ManifestError

logger = logging.getLogger(__name__)

_HEADER = ["run_id", "case_id", "input_text", "context_json"]


class ExternalResult(BaseModel):
    """workbuddy 侧跑完后回传的单条结果"""

    case_id: str
    actual_output: str


def build_manifest(run_id: str, cases: list[EvalCase]) -> str:
    """生成 workflow 类 skill 的待执行清单（CSV）"""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(_HEADER)
    for case in cases:
        writer.writerow([run_id, case.id, case.input_text, json.dumps(case.context, ensure_ascii=False)])
    return buf.getvalue()


def parse_result_file(
    content: str, expected_run_id: str, known_case_ids: set[str] | None = None
) -> list[ExternalResult]:
    """解析结果文件并校验：run_id 必须一致，case_id 必须在已知集合内"""
    reader = csv.DictReader(io.StringIO(content))
    rows = list(reader)
    if not rows:
        raise ManifestError("empty result file")
    if not reader.fieldnames or not {"run_id", "case_id", "actual_output"} <= set(reader.fieldnames):
        raise ManifestError(f"missing columns: expected run_id,case_id,actual_output; got {reader.fieldnames}")
    bad_run = [r for r in rows if r.get("run_id") != expected_run_id]
    if bad_run:
        raise ManifestError(
            f"run_id mismatch: expected {expected_run_id!r}, got {bad_run[0].get('run_id')!r}"
        )
    results = [ExternalResult(case_id=r["case_id"], actual_output=r["actual_output"]) for r in rows]
    if known_case_ids is not None:
        unknown = [r.case_id for r in results if r.case_id not in known_case_ids]
        if unknown:
            raise ManifestError(f"unknown case_ids: {unknown[:5]}")
    return results
