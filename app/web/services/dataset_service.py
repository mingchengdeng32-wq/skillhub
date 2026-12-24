"""DatasetService：用例集 YAML 导入导出（往返等价，单条错误不致命）"""
import json
import logging

import yaml
from pydantic import BaseModel, ValidationError

from app.domain.case import EvalCase
from app.web.repos.dataset_repo import DatasetRepo

logger = logging.getLogger(__name__)


class ImportResult(BaseModel):
    """YAML 导入结果：逐条统计新增/更新，单条失败只记入 errors 不中断"""

    added: int = 0
    updated: int = 0
    errors: list[str] = []


class DatasetService:
    """数据集导入导出业务逻辑，依赖 DatasetRepo 持久化"""

    def __init__(self, repo: DatasetRepo) -> None:
        self.repo = repo

    def export_yaml(self, dataset_id: int) -> str:
        """用例行还原为 EvalCase 列表导出 YAML；默认值字段不写入，保持可读"""
        cases = []
        for r in self.repo.cases_of(dataset_id):
            case = EvalCase(
                id=r["case_no"],
                input_text=r["input_text"],
                context=json.loads(r["context"] or "{}"),
                expected_output=r["expected_output"] or "",
                judge_config=json.loads(r["judge_config"] or "{}"),
            )
            dumped = case.model_dump(exclude_defaults=True)
            # exclude_defaults 会丢掉各断言的 type 默认值，补回 discriminator 保证可再导入
            assertions = dumped.get("judge_config", {}).get("assertions", [])
            for raw_assertion, dumped_assertion in zip(case.judge_config.assertions, assertions):
                dumped_assertion["type"] = raw_assertion.type.value
            cases.append(dumped)
        return yaml.safe_dump(cases, allow_unicode=True, sort_keys=False)

    def import_yaml(self, dataset_id: int, raw: bytes) -> ImportResult:
        """导入 YAML：逐条 EvalCase 校验，case_no 冲突更新、否则新增"""
        result = ImportResult()
        try:
            items = yaml.safe_load(raw.decode("utf-8"))
        except (yaml.YAMLError, UnicodeDecodeError) as exc:
            result.errors.append(f"YAML 解析失败: {exc}")
            return result
        if items is None:
            return result
        if not isinstance(items, list):
            result.errors.append("YAML 顶层必须是 EvalCase 列表")
            return result
        for idx, item in enumerate(items):
            try:
                case = EvalCase.model_validate(item)
            except ValidationError as exc:
                # 单条失败收集错误（含用例编号）并继续后续条目
                case_id = item.get("id") if isinstance(item, dict) else None
                result.errors.append(f"case {case_id or idx}: {exc.errors()[0]['msg']}")
                continue
            payload = (
                case.id,
                case.input_text,
                json.dumps(case.context, ensure_ascii=False),
                case.expected_output,
                case.judge_config.model_dump_json(),
            )
            existing = self.repo.find_case_by_no(dataset_id, case.id)
            if existing is None:
                self.repo.add_case(dataset_id, *payload)
                result.added += 1
            else:
                self.repo.update_case(int(existing["id"]), *payload)
                result.updated += 1
        logger.info(
            "dataset %s yaml import: added=%s updated=%s errors=%s",
            dataset_id, result.added, result.updated, len(result.errors),
        )
        return result
