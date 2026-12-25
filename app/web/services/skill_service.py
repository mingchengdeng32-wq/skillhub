"""SkillService：导入预览、确认入库（版本自增）、版本间字段级 diff"""
import logging

from pydantic import BaseModel, PrivateAttr, ValidationError

from app.domain.errors import SkillImportError, SkillSpecError
from app.domain.importers import WorkbuddyImporter
from app.domain.spec import SkillSpec
from app.web.repos.skill_repo import SkillRepo

logger = logging.getLogger(__name__)


class ImportPreview(BaseModel):
    """上传文件的解析预览：成功展示摘要，失败收集错误列表"""

    name: str = ""
    skill_type: str = ""
    variables: list[str] = []
    prompt_excerpt: str = ""
    errors: list[str] = []

    # 不入库/不序列化的私有属性：原始上传内容，confirm_import 用来重新解析完整 spec
    _raw: bytes = PrivateAttr(default=b"")

    def attach_raw(self, raw: bytes) -> "ImportPreview":
        """由路由层在 preview 成功后挂上原始 bytes，供确认入库复用"""
        self._raw = raw
        return self


class FieldChange(BaseModel):
    """两个版本间单个字段的变更"""

    field: str
    old: str
    new: str


class SkillService:
    """skill 导入与版本 diff 业务逻辑，依赖 SkillRepo 持久化"""

    def __init__(self, repo: SkillRepo) -> None:
        self.repo = repo
        self._importer = WorkbuddyImporter()

    def preview(self, raw: bytes) -> ImportPreview:
        """解析上传内容生成预览；任何解析/校验失败都收集到 errors，不抛异常"""
        try:
            spec = self._importer.parse(raw)
        except SkillImportError as exc:
            # 字段级错误展开为一行一条，便于页面直接展示
            return ImportPreview(errors=[f"{e.field}: {e.message}" for e in exc.field_errors])
        except SkillSpecError as exc:
            return ImportPreview(errors=[str(exc)])
        except ValidationError as exc:
            return ImportPreview(errors=[str(exc.errors()[0])])
        # 原始 bytes 随预览对象携带，confirm_import 无需再次上传
        return ImportPreview(
            name=spec.name,
            skill_type=spec.skill_type.value,
            variables=[v.name for v in spec.variables],
            prompt_excerpt=(spec.prompt_template or "")[:300],
        ).attach_raw(raw)

    def confirm_import(self, preview: ImportPreview) -> int:
        """按预览结果入库：同名 skill 版本自增，返回新 version_id"""
        if preview.errors:
            raise ValueError("import preview has errors")
        if not preview._raw:
            raise ValueError("preview is detached from raw bytes; re-preview via upload token")
        # 重新解析拿到完整 spec 快照（preview 只携带摘要字段）
        spec: SkillSpec = self._importer.parse(preview._raw)
        skill = self.repo.find_by_name(spec.name)
        skill_id = int(skill["id"]) if skill else self.repo.create_skill(spec.name)
        version_no = self.repo.add_version(skill_id, spec.skill_type.value, spec.model_dump_json())
        logger.info("skill imported: %s v%s", spec.name, version_no)
        return int(self.repo.get_version_by_no(skill_id, version_no)["id"])

    def diff_versions(self, a_id: int, b_id: int) -> list[FieldChange]:
        """两个版本快照反序列化后做字段级比较，相同返回空列表"""
        a = SkillSpec.model_validate_json(self.repo.get_version(a_id)["spec_snapshot"])
        b = SkillSpec.model_validate_json(self.repo.get_version(b_id)["spec_snapshot"])
        changes: list[FieldChange] = []
        if a.prompt_template != b.prompt_template:
            changes.append(FieldChange(
                field="prompt_template", old=a.prompt_template or "", new=b.prompt_template or ""
            ))
        if a.workflow_def != b.workflow_def:
            changes.append(FieldChange(
                field="workflow_def", old=str(a.workflow_def or ""), new=str(b.workflow_def or "")
            ))
        # 模型配置：model / temperature / max_tokens 逐字段比
        for attr in ("model", "temperature", "max_tokens"):
            old_v = getattr(a.model_defaults, attr)
            new_v = getattr(b.model_defaults, attr)
            if old_v != new_v:
                changes.append(FieldChange(field=attr, old=str(old_v), new=str(new_v)))
        # 变量按 name 对齐：新增/删除/改类型各一条，改类型渲染 "name: t1 -> t2"
        a_vars = {v.name: v for v in a.variables}
        b_vars = {v.name: v for v in b.variables}
        for name in a_vars.keys() - b_vars.keys():
            changes.append(FieldChange(field="variable", old=name, new=""))
        for name in b_vars.keys() - a_vars.keys():
            changes.append(FieldChange(field="variable", old="", new=name))
        for name in a_vars.keys() & b_vars.keys():
            t_old = a_vars[name].vtype.value
            t_new = b_vars[name].vtype.value
            if t_old != t_new:
                changes.append(
                    FieldChange(field="variable", old=name, new=f"{name}: {t_old} -> {t_new}")
                )
        return changes
