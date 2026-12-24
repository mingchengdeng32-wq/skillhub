"""WorkbuddyImporter 的单元测试"""
import pytest

from app.domain.errors import SkillImportError
from app.domain.importers import WorkbuddyImporter
from app.domain.spec import SkillType


VALID_YAML = """
name: 费用审核助手
type: prompt
config:
  prompt: "请审核以下报销单：{document}"
  variables:
    - name: document
      type: string
      required: true
  model:
    model: qwen-max
    temperature: 0.0
"""

VALID_WORKFLOW = """
name: 报销流程
type: workflow
workflow:
  nodes: [a, b]
"""


def test_parse_valid_prompt_yaml():
    spec = WorkbuddyImporter().parse(VALID_YAML.encode("utf-8"))
    assert spec.name == "费用审核助手"
    assert spec.skill_type == SkillType.PROMPT
    assert spec.variables[0].name == "document"
    assert spec.model_defaults.model == "qwen-max"


def test_parse_valid_workflow():
    spec = WorkbuddyImporter().parse(VALID_WORKFLOW.encode("utf-8"))
    assert spec.skill_type == SkillType.WORKFLOW
    assert spec.workflow_def == {"nodes": ["a", "b"]}


def test_parse_json_also_works():
    raw = b'{"name": "j", "type": "prompt", "config": {"prompt": "hi {x}", "variables": [{"name": "x"}]}}'
    spec = WorkbuddyImporter().parse(raw)
    assert spec.name == "j"


def test_missing_name_reports_field_error():
    with pytest.raises(SkillImportError) as ei:
        WorkbuddyImporter().parse(b"type: prompt\nconfig:\n  prompt: hi")
    fields = [fe.field for fe in ei.value.field_errors]
    assert "name" in fields


def test_invalid_type_reports_field_error():
    with pytest.raises(SkillImportError) as ei:
        WorkbuddyImporter().parse(b"name: x\ntype: agent\nconfig:\n  prompt: hi")
    assert any(fe.field == "type" for fe in ei.value.field_errors)


def test_prompt_missing_prompt_reports_field_error():
    with pytest.raises(SkillImportError) as ei:
        WorkbuddyImporter().parse(b"name: x\ntype: prompt\nconfig: {}")
    assert any(fe.field == "config.prompt" for fe in ei.value.field_errors)


def test_workflow_missing_def_reports_field_error():
    with pytest.raises(SkillImportError) as ei:
        WorkbuddyImporter().parse(b"name: x\ntype: workflow")
    assert any(fe.field == "workflow" for fe in ei.value.field_errors)


def test_garbage_input_reports_file_error():
    with pytest.raises(SkillImportError) as ei:
        WorkbuddyImporter().parse(b"\xff\xfe{{{ not any format")
    assert ei.value.field_errors[0].field == "file"


def test_spec_validation_wrapped_as_import_error():
    # prompt 引用了未定义变量 {ghost}，应被包装为 SkillImportError
    raw = b'name: x\ntype: prompt\nconfig:\n  prompt: "hi {ghost}"\n'
    with pytest.raises(SkillImportError) as ei:
        WorkbuddyImporter().parse(raw)
    assert ei.value.field_errors[0].field == "spec"


def test_scalar_config_reports_field_error():
    # config 非 mapping 时必须报字段级错误而非 AttributeError
    with pytest.raises(SkillImportError) as ei:
        WorkbuddyImporter().parse(b"name: x\ntype: prompt\nconfig: hello")
    assert any(fe.field == "config" for fe in ei.value.field_errors)


def test_scalar_model_reports_field_error():
    # config.model 非 mapping 时必须报字段级错误而非 AttributeError
    with pytest.raises(SkillImportError) as ei:
        WorkbuddyImporter().parse(b"name: x\ntype: prompt\nconfig:\n  prompt: hi\n  model: qwen-max")
    assert any(fe.field == "config.model" for fe in ei.value.field_errors)
