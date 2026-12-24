"""DatasetService 单元测试：YAML 导入导出往返、同编号更新、单条错误不致命"""
import pytest

from app.web import db as dbmod
from app.web.repos.dataset_repo import DatasetRepo
from app.web.services.dataset_service import DatasetService

CASES_YAML = """
- id: c1
  input_text: 餐饮发票800元无税号
  context: {}
  expected_output: "驳回"
  judge_config:
    threshold: 0.8
    assertions:
      - {type: keyword, keywords: ["驳回"], mode: include}
""".encode().decode()


def _svc(tmp_path):
    conn = dbmod.connect(tmp_path / "s.db")
    dbmod.init_schema(conn)
    return DatasetService(DatasetRepo(conn))


def test_export_import_roundtrip(tmp_path):
    svc = _svc(tmp_path)
    ds = svc.repo.create_dataset("报销审核集", "")
    svc.import_yaml(ds, CASES_YAML.encode())
    out = svc.export_yaml(ds)
    ds2 = svc.repo.create_dataset("还原集", "")
    result = svc.import_yaml(ds2, out.encode())
    assert result.errors == [] and result.added == 1
    assert [r["case_no"] for r in svc.repo.cases_of(ds)] == \
           [r["case_no"] for r in svc.repo.cases_of(ds2)]


def test_import_updates_existing_case_no(tmp_path):
    svc = _svc(tmp_path)
    ds = svc.repo.create_dataset("d", "")
    svc.import_yaml(ds, CASES_YAML.encode())
    result = svc.import_yaml(ds, CASES_YAML.encode())
    assert result.updated >= 1 and result.added == 0


def test_import_bad_entry_collected_not_fatal(tmp_path):
    svc = _svc(tmp_path)
    ds = svc.repo.create_dataset("d", "")
    bad = CASES_YAML + "\n- id: c9\n  input_text: x\n  judge_config:\n    threshold: not-a-number\n"
    result = svc.import_yaml(ds, bad.encode())
    assert result.errors and "c9" in result.errors[0]  # 错误含用例编号
