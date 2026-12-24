"""SkillService 单元测试：导入→版本自增→diff→坏文件错误收集

注：YAML 采用 workbuddy 导出的真实嵌套结构（config 下挂 prompt/variables/model），
与 tests/unit/domain/test_importers.py 的样例保持一致。
"""
import pytest

from app.web import db as dbmod
from app.web.repos.skill_repo import SkillRepo
from app.web.services.skill_service import FieldChange, ImportPreview, SkillService

YAML_V1 = """\
name: 报销审核
type: prompt
config:
  prompt: "你是一名财务审核专家。审核：{input_text}"
  variables:
    - {name: input_text, type: string}
  model: {name: qwen-max}
"""


def _svc(tmp_path):
    conn = dbmod.connect(tmp_path / "s.db")
    dbmod.init_schema(conn)
    return SkillService(SkillRepo(conn))


def test_import_creates_skill_and_version_one(tmp_path):
    svc = _svc(tmp_path)
    vid = svc.confirm_import(svc.preview(YAML_V1.encode()))
    assert svc.repo.get_version(vid)["version_no"] == 1


def test_same_name_imports_increments_version(tmp_path):
    svc = _svc(tmp_path)
    svc.confirm_import(svc.preview(YAML_V1.encode()))
    v2 = YAML_V1.replace("审核：", "严格审核：")
    vid2 = svc.confirm_import(svc.preview(v2.encode()))
    assert svc.repo.get_version(vid2)["version_no"] == 2
    assert len(svc.repo.versions_of(1)) == 2


def test_diff_versions_reports_prompt_change(tmp_path):
    svc = _svc(tmp_path)
    a = svc.confirm_import(svc.preview(YAML_V1.encode()))
    v2 = YAML_V1.replace("审核：", "严格审核：")
    b = svc.confirm_import(svc.preview(v2.encode()))
    changes = svc.diff_versions(a, b)
    assert any(c.field == "prompt_template" and "严格" in c.new for c in changes)


def test_preview_bad_file_collects_errors(tmp_path):
    svc = _svc(tmp_path)
    p = svc.preview(b"name: [broken")
    assert p.errors  # 不抛异常


def test_preview_success_fields(tmp_path):
    svc = _svc(tmp_path)
    p = svc.preview(YAML_V1.encode())
    assert isinstance(p, ImportPreview)
    assert p.errors == []
    assert p.name == "报销审核"
    assert p.skill_type == "prompt"
    assert p.variables == ["input_text"]
    assert "审核" in p.prompt_excerpt


def test_confirm_import_with_errors_raises(tmp_path):
    svc = _svc(tmp_path)
    p = svc.preview(b"name: [broken")
    with pytest.raises(ValueError):
        svc.confirm_import(p)


def test_diff_identical_returns_empty(tmp_path):
    svc = _svc(tmp_path)
    a = svc.confirm_import(svc.preview(YAML_V1.encode()))
    changes = svc.diff_versions(a, a)
    assert changes == []


def test_list_skills_shows_latest_version_and_count(tmp_path):
    svc = _svc(tmp_path)
    svc.confirm_import(svc.preview(YAML_V1.encode()))
    v2 = YAML_V1.replace("审核：", "严格审核：")
    svc.confirm_import(svc.preview(v2.encode()))
    rows = svc.repo.list_skills()
    assert len(rows) == 1
    assert rows[0]["name"] == "报销审核"
    assert rows[0]["latest_version_no"] == 2
    assert rows[0]["version_count"] == 2
