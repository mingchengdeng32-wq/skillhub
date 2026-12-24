"""领域异常体系的单元测试"""
import pytest

from app.domain.errors import (
    DomainError,
    FieldError,
    GatewayError,
    JudgeError,
    ManifestError,
    ScorerError,
    SkillImportError,
    SkillSpecError,
)


def test_field_error_is_frozen():
    err = FieldError(field="name", message="missing", raw_value="None")
    with pytest.raises(AttributeError):
        err.field = "other"  # type: ignore[misc]


def test_import_error_carries_field_errors():
    fe = FieldError(field="name", message="missing required field")
    err = SkillImportError([fe])
    assert len(err.field_errors) == 1
    assert err.field_errors[0].field == "name"
    assert "1 field error" in str(err)


def test_all_errors_inherit_domain_error():
    for cls in (SkillSpecError, SkillImportError, GatewayError, JudgeError, ManifestError, ScorerError):
        assert issubclass(cls, DomainError)
