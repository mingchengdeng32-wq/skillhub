"""skill 文件导入适配器：任何导出格式最终映射为 SkillSpec"""
import json
import logging
from typing import Any, Protocol

import yaml
from pydantic import ValidationError

from app.domain.errors import FieldError, SkillImportError, SkillSpecError
from app.domain.spec import ModelConfig, SkillSpec, SkillType, VariableDef, VariableType

logger = logging.getLogger(__name__)


class SkillImporter(Protocol):
    def parse(self, raw: bytes) -> SkillSpec:
        ...


class WorkbuddyImporter:
    """workbuddy 导出文件导入器（v1 假设结构，见模块 docstring 与设计文档风险表）

    假设导出结构：
        name: str
        type: "prompt" | "workflow"
        config:
          prompt: str              # prompt 类必填
          variables: [{name, type, required, default, description}]
          model: {model, temperature, max_tokens, seed}
        workflow: dict             # workflow 类必填
    映射失败抛 SkillImportError，携带字段级错误明细。
    """

    def parse(self, raw: bytes) -> SkillSpec:
        data = self._load(raw)
        errors: list[FieldError] = []

        name = data.get("name")
        if not name:
            errors.append(FieldError("name", "missing required field", str(name)))

        skill_type = self._map_type(data.get("type", "prompt"), errors)
        config = data.get("config") or {}
        if not isinstance(config, dict):
            errors.append(FieldError("config", "must be a mapping", str(config)))
            config = {}  # 占位；errors 非空最终会抛 SkillImportError

        prompt_template: str | None = None
        workflow_def: dict[str, Any] | None = None
        if skill_type == SkillType.PROMPT:
            prompt_template = config.get("prompt")
            if not prompt_template:
                errors.append(
                    FieldError("config.prompt", "missing required field", str(prompt_template))
                )
        else:
            workflow_def = data.get("workflow") or config.get("workflow")
            if not workflow_def:
                errors.append(
                    FieldError("workflow", "missing required field for workflow skill", "")
                )

        variables = self._map_variables(config.get("variables") or [], errors)
        model_defaults = self._map_model(config.get("model") or {}, errors)

        if errors:
            raise SkillImportError(errors)
        try:
            return SkillSpec(
                name=str(name),
                skill_type=skill_type,
                prompt_template=prompt_template,
                workflow_def=workflow_def,
                variables=variables,
                model_defaults=model_defaults,
            )
        except (SkillSpecError, ValidationError) as e:
            logger.debug("spec validation failed after mapping: %s", e)
            raise SkillImportError([FieldError("spec", str(e), "")]) from e

    def _load(self, raw: bytes) -> dict[str, Any]:
        text = raw.decode("utf-8", errors="replace")
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            try:
                data = yaml.safe_load(text)
            except yaml.YAMLError:
                raise SkillImportError(
                    [FieldError("file", "not valid JSON or YAML", text[:200])]
                ) from None
        if not isinstance(data, dict):
            raise SkillImportError(
                [FieldError("file", "top-level must be a mapping", str(type(data)))]
            )
        return data

    def _map_type(self, raw: Any, errors: list[FieldError]) -> SkillType:
        try:
            return SkillType(str(raw))
        except ValueError:
            errors.append(FieldError("type", "must be 'prompt' or 'workflow'", str(raw)))
            return SkillType.PROMPT  # 占位；errors 非空最终会抛 SkillImportError

    def _map_variables(self, raw_list: Any, errors: list[FieldError]) -> list[VariableDef]:
        variables: list[VariableDef] = []
        if not isinstance(raw_list, list):
            errors.append(FieldError("config.variables", "must be a list", str(raw_list)))
            return variables
        for i, item in enumerate(raw_list):
            if not isinstance(item, dict) or not item.get("name"):
                errors.append(
                    FieldError(f"config.variables[{i}].name", "missing required field", str(item))
                )
                continue
            try:
                variables.append(
                    VariableDef(
                        name=str(item["name"]),
                        vtype=VariableType(str(item.get("type", "string"))),
                        required=bool(item.get("required", True)),
                        default=item.get("default"),
                        description=str(item.get("description", "")),
                    )
                )
            except (ValueError, ValidationError) as e:
                errors.append(FieldError(f"config.variables[{i}]", str(e), str(item)))
        return variables

    def _map_model(self, raw: Any, errors: list[FieldError]) -> ModelConfig:
        if not isinstance(raw, dict):
            errors.append(FieldError("config.model", "must be a mapping", str(raw)))
            return ModelConfig(model="unknown")
        try:
            return ModelConfig(
                model=str(raw.get("model", "unknown")),
                temperature=float(raw.get("temperature", 0.0)),
                max_tokens=int(raw.get("max_tokens", 2048)),
                seed=raw.get("seed"),
            )
        except (TypeError, ValueError, ValidationError) as e:
            errors.append(FieldError("config.model", str(e), str(raw)))
            return ModelConfig(model="unknown")
