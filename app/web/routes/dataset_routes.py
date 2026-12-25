"""数据集路由：列表/新建、详情、用例填空式表单（断言编辑器）、YAML 导入导出

断言编辑器固定渲染 5 组断言行，未填类型即忽略该组；表单 → JudgeConfig 的
转换集中在模块级 case_form_to_judge_config（T8 反馈修订流程复用）。
"""
import json
import logging

from fastapi import APIRouter, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from pydantic import ValidationError

from app.domain.case import EvalCase
from app.web.deps import Deps
from app.web.repos.dataset_repo import DatasetRepo
from app.web.services.dataset_service import DatasetService

logger = logging.getLogger(__name__)

# 断言编辑器固定行数：不填类型的行直接忽略
_ASSERTION_SLOT_COUNT = 5


def case_form_to_judge_config(form) -> dict:
    """表单数据（支持 getlist）→ JudgeConfig 兼容 dict，键名与 domain 一致

    每组断言行：类型下拉 keyword_include/keyword_exclude/regex/numeric；
    keyword 用逗号分隔词表；regex 有 pattern + must_match 勾选；
    numeric 按 op（eq/range/precision）取 expected/min_value/max_value/precision。
    阈值缺省 0.8；rubric 非空才挂 llm。threshold 非数字抛 ValueError 由路由回显。
    """
    threshold_raw = form.get("threshold")
    threshold = 0.8 if threshold_raw in (None, "") else float(str(threshold_raw))

    assertions: list[dict] = []
    for i in range(_ASSERTION_SLOT_COUNT):
        atype = str(form.get(f"assert_type_{i}") or "")
        if atype == "keyword_include" or atype == "keyword_exclude":
            raw = str(form.get(f"keywords_{i}") or "")
            keywords = [w.strip() for w in raw.split(",") if w.strip()]
            if not keywords:
                continue
            assertions.append({
                "type": "keyword",
                "keywords": keywords,
                "mode": "include" if atype == "keyword_include" else "exclude",
            })
        elif atype == "regex":
            pattern = str(form.get(f"pattern_{i}") or "").strip()
            if not pattern:
                continue
            assertions.append({
                "type": "regex",
                "pattern": pattern,
                "must_match": bool(form.get(f"must_match_{i}")),
            })
        elif atype == "numeric":
            op = str(form.get(f"numeric_op_{i}") or "eq")
            entry: dict = {"type": "numeric", "op": op}
            expected = str(form.get(f"expected_{i}") or "").strip()
            min_value = str(form.get(f"min_value_{i}") or "").strip()
            max_value = str(form.get(f"max_value_{i}") or "").strip()
            precision = str(form.get(f"precision_{i}") or "").strip()
            if expected:
                entry["expected"] = float(expected)
            if min_value:
                entry["min_value"] = float(min_value)
            if max_value:
                entry["max_value"] = float(max_value)
            if precision:
                entry["precision"] = int(precision)
            assertions.append(entry)

    config: dict = {"assertions": assertions, "threshold": threshold}
    rubric = str(form.get("rubric") or "").strip()
    if rubric:
        config["llm"] = {"rubric": rubric}
    return config


def _case_to_form_values(row) -> dict:
    """用例行 → 表单回填值；编辑模式预填各断言行"""
    case = EvalCase.model_validate({
        "id": row["case_no"],
        "input_text": row["input_text"],
        "context": json.loads(row["context"] or "{}"),
        "expected_output": row["expected_output"] or "",
        "judge_config": json.loads(row["judge_config"] or "{}"),
    })
    values = {
        "case_no": case.id,
        "input_text": case.input_text,
        "context": json.dumps(case.context, ensure_ascii=False),
        "expected_output": case.expected_output,
        "threshold": case.judge_config.threshold,
        "rubric": case.judge_config.llm.rubric if case.judge_config.llm else "",
        "slots": [],
    }
    for a in case.judge_config.assertions:
        if a.type.value == "keyword":
            values["slots"].append({
                "assert_type": f"keyword_{a.mode}",
                "keywords": ",".join(a.keywords),
                "pattern": "", "must_match": True,
                "numeric_op": "eq", "expected": "", "min_value": "",
                "max_value": "", "precision": "",
            })
        elif a.type.value == "regex":
            values["slots"].append({
                "assert_type": "regex", "keywords": "",
                "pattern": a.pattern, "must_match": a.must_match,
                "numeric_op": "eq", "expected": "", "min_value": "",
                "max_value": "", "precision": "",
            })
        elif a.type.value == "numeric":
            values["slots"].append({
                "assert_type": "numeric", "keywords": "", "pattern": "",
                "must_match": True, "numeric_op": a.op,
                "expected": a.expected if a.expected is not None else "",
                "min_value": a.min_value if a.min_value is not None else "",
                "max_value": a.max_value if a.max_value is not None else "",
                "precision": a.precision if a.precision is not None else "",
            })
    while len(values["slots"]) < _ASSERTION_SLOT_COUNT:
        values["slots"].append({
            "assert_type": "", "keywords": "", "pattern": "", "must_match": True,
            "numeric_op": "eq", "expected": "", "min_value": "",
            "max_value": "", "precision": "",
        })
    return values


def _empty_form_values() -> dict:
    """新建模式：5 组空断言行"""
    return {
        "case_no": "", "input_text": "", "context": "", "expected_output": "",
        "threshold": 0.8, "rubric": "",
        "slots": [{
            "assert_type": "", "keywords": "", "pattern": "", "must_match": True,
            "numeric_op": "eq", "expected": "", "min_value": "",
            "max_value": "", "precision": "",
        }] * _ASSERTION_SLOT_COUNT,
    }


def build_router(deps: Deps) -> APIRouter:
    """数据集路由工厂：通过 deps 取连接与模板"""
    router = APIRouter()
    repo = DatasetRepo(deps.conn)
    svc = DatasetService(repo)

    @router.get("/datasets")
    def datasets_page(request: Request) -> HTMLResponse:
        rows = repo.list_datasets()
        datasets = []
        for d in rows:
            # 每集反馈角标：待处理计数 + 转 engineer 单独样式（T8 标注闭环）
            feedback = repo.pending_for_dataset(int(d["id"]))
            pending = sum(1 for f in feedback if f["status"] == "pending")
            escalated = sum(1 for f in feedback if f["status"] == "escalated")
            datasets.append({
                "id": d["id"], "name": d["name"], "description": d["description"],
                "case_count": d["case_count"],
                "pending_count": pending, "escalated_count": escalated,
            })
        return deps.templates.TemplateResponse(
            request, "datasets.html", {"datasets": datasets}
        )

    @router.post("/datasets")
    def create_dataset(
        request: Request, name: str = Form(...), description: str = Form("")
    ) -> RedirectResponse:
        dataset_id = repo.create_dataset(name.strip(), description.strip())
        logger.info("dataset created: %s", dataset_id)
        return RedirectResponse(f"/datasets/{dataset_id}", status_code=302)

    @router.get("/datasets/{dataset_id}")
    def dataset_detail(request: Request, dataset_id: int) -> HTMLResponse:
        dataset = repo.get_dataset(dataset_id)
        rows = repo.cases_of(dataset_id)
        # 用例行反序列化出断言数 / LLM 有无，供表格渲染
        cases = []
        for r in rows:
            try:
                case = EvalCase.model_validate({
                    "id": r["case_no"],
                    "input_text": r["input_text"],
                    "context": json.loads(r["context"] or "{}"),
                    "expected_output": r["expected_output"] or "",
                    "judge_config": json.loads(r["judge_config"] or "{}"),
                })
                cases.append({
                    "pk": r["id"], "case_no": r["case_no"],
                    "summary": case.input_text[:50],
                    "assertion_count": len(case.judge_config.assertions),
                    "has_llm": case.judge_config.llm is not None,
                })
            except ValidationError:
                # 库里存在历史脏数据时不拖垮详情页，该行只显示编号
                cases.append({
                    "pk": r["id"], "case_no": r["case_no"], "summary": "(数据异常)",
                    "assertion_count": 0, "has_llm": False,
                })
        feedback = repo.pending_for_dataset(dataset_id)
        return deps.templates.TemplateResponse(
            request, "dataset_detail.html",
            {"dataset": dataset, "cases": cases, "feedback": feedback,
             "pending_count": sum(1 for f in feedback if f["status"] == "pending")},
        )

    @router.post("/datasets/{dataset_id}/import")
    async def import_yaml(request: Request, dataset_id: int, file: UploadFile) -> RedirectResponse:
        # 前置存在性校验：数据集不存在返回 404，避免 add_case 外键 IntegrityError 冒成 500
        try:
            repo.get_dataset(dataset_id)
        except LookupError:
            raise HTTPException(status_code=404, detail="dataset not found") from None
        raw = await file.read()
        result = svc.import_yaml(dataset_id, raw)
        # 简化处理：导入结果以查询参数带回详情页展示（T8 再迭代展示样式）
        qs = f"?added={result.added}&updated={result.updated}"
        if result.errors:
            qs += "&import_error=" + result.errors[0]
        return RedirectResponse(f"/datasets/{dataset_id}{qs}", status_code=302)

    @router.get("/datasets/{dataset_id}/export.yaml")
    def export_yaml(request: Request, dataset_id: int) -> PlainTextResponse:
        # 不存在显式映射 404：FastAPI 不会自动接住 LookupError，放任则 500
        try:
            repo.get_dataset(dataset_id)
        except LookupError:
            raise HTTPException(status_code=404, detail="dataset not found") from None
        content = svc.export_yaml(dataset_id)
        return PlainTextResponse(
            content,
            media_type="application/x-yaml",
            headers={"Content-Disposition": f"attachment; filename=dataset_{dataset_id}.yaml"},
        )

    @router.post("/annotations/{annotation_id}/resolve")
    def resolve_annotation(
        request: Request, annotation_id: int,
        action: str = Form(...), note: str = Form(""),
    ) -> RedirectResponse:
        """处置标注反馈：采纳→跳用例编辑（保存后落定）；拒绝→必填理由；转交→engineer

        反馈只能处置一次：非 pending 一律 400（防止队列被重复操作稀释审计语义）。
        """
        annotation = repo.get_annotation(annotation_id)
        if annotation is None:
            raise HTTPException(status_code=404, detail="annotation not found")
        if annotation["status"] != "pending":
            raise HTTPException(status_code=400, detail="该反馈已处理，不能重复处置")
        if action not in ("adopt", "reject", "escalate"):
            raise HTTPException(status_code=400, detail=f"未知处置动作: {action}")
        if action == "reject" and not note.strip():
            raise HTTPException(status_code=400, detail="拒绝必须填写理由")
        dataset_id = repo.dataset_id_of_run_case(int(annotation["run_case_id"]))
        if dataset_id is None:
            raise HTTPException(status_code=400, detail="对应用例记录已不存在")
        if action == "adopt":
            # 采纳：跳到该用例编辑页修订标准，保存成功后才落定 adopted
            run_case = repo.run_case(int(annotation["run_case_id"]))
            case = (repo.find_case_by_no(dataset_id, str(run_case["case_no"]))
                    if run_case is not None else None)
            if case is None:
                raise HTTPException(status_code=400, detail="对应用例已从数据集删除，无法采纳")
            return RedirectResponse(
                f"/datasets/{dataset_id}/cases/{case['id']}/edit"
                f"?from_annotation={annotation_id}",
                status_code=302,
            )
        repo.resolve(annotation_id, action, note.strip())
        logger.info("annotation resolved: %s -> %s", annotation_id, action)
        return RedirectResponse(f"/datasets/{dataset_id}", status_code=302)

    def _render_case_form(request: Request, dataset_id: int, pk: int | None,
                          values: dict, error: str = "",
                          from_annotation: int | None = None) -> HTMLResponse:
        dataset = repo.get_dataset(dataset_id)
        return deps.templates.TemplateResponse(
            request, "case_form.html",
            {"dataset": dataset, "pk": pk, "values": values, "error": error,
             "from_annotation": from_annotation},
        )

    @router.get("/datasets/{dataset_id}/cases/new")
    def case_new(request: Request, dataset_id: int) -> HTMLResponse:
        return _render_case_form(request, dataset_id, None, _empty_form_values())

    @router.get("/datasets/{dataset_id}/cases/{pk}/edit")
    def case_edit(request: Request, dataset_id: int, pk: int,
                  from_annotation: int | None = None) -> HTMLResponse:
        row = _get_case(pk, dataset_id)
        return _render_case_form(request, dataset_id, pk, _case_to_form_values(row),
                                 from_annotation=from_annotation)

    @router.post("/datasets/{dataset_id}/cases/new", response_model=None)
    async def case_create(request: Request, dataset_id: int) -> HTMLResponse | RedirectResponse:
        form = await request.form()
        return _save_case(request, dataset_id, None, form)

    @router.post("/datasets/{dataset_id}/cases/{pk}/edit", response_model=None)
    async def case_update(request: Request, dataset_id: int, pk: int) -> HTMLResponse | RedirectResponse:
        form = await request.form()
        return _save_case(request, dataset_id, pk, form)

    def _get_case(pk: int, dataset_id: int):
        row = repo.cases_of(dataset_id)
        for r in row:
            if int(r["id"]) == pk:
                return r
        raise HTTPException(status_code=404, detail="case not found")

    def _save_case(request: Request, dataset_id: int, pk: int | None, form) -> HTMLResponse | RedirectResponse:
        """表单 → JudgeConfig → EvalCase 校验 → 落库；非法输入回显错误（200）"""
        # 采纳标注来源：隐藏字段透传，保存成功后反馈落定 adopted；
        # 非数字一律视为缺省（防手改隐藏字段把 int() 打穿成 500）
        from_annotation_raw = form.get("from_annotation")
        try:
            from_annotation = int(from_annotation_raw) if from_annotation_raw else None
        except ValueError:
            from_annotation = None
        values = {
            "case_no": str(form.get("case_no") or "").strip(),
            "input_text": str(form.get("input_text") or ""),
            "context": str(form.get("context") or "").strip(),
            "expected_output": str(form.get("expected_output") or ""),
            "threshold": form.get("threshold") or "0.8",
            "rubric": str(form.get("rubric") or ""),
            "slots": [],  # 校验失败时仅回填基础字段，断言行重填
        }
        context_raw = values["context"] or "{}"
        try:
            context = json.loads(context_raw)
            if not isinstance(context, dict):
                raise ValueError("context 必须是 JSON 对象")
        except (json.JSONDecodeError, ValueError) as exc:
            return _render_case_form(request, dataset_id, pk, values,
                                     f"变量 context 不是合法 JSON：{exc}",
                                     from_annotation=from_annotation)
        try:
            judge_config = case_form_to_judge_config(form)
        except ValueError as exc:
            return _render_case_form(request, dataset_id, pk, values, f"表单参数错误：{exc}",
                                     from_annotation=from_annotation)
        try:
            case = EvalCase.model_validate({
                "id": values["case_no"],
                "input_text": values["input_text"],
                "context": context,
                "expected_output": values["expected_output"],
                "judge_config": judge_config,
            })
        except ValidationError as exc:
            first = exc.errors()[0]
            return _render_case_form(
                request, dataset_id, pk, values,
                f"用例校验失败 {'.'.join(str(l) for l in first['loc'])}: {first['msg']}",
                from_annotation=from_annotation,
            )
        payload = (
            case.id, case.input_text,
            json.dumps(case.context, ensure_ascii=False),
            case.expected_output, case.judge_config.model_dump_json(),
        )
        if pk is None:
            repo.add_case(dataset_id, *payload)
        else:
            _get_case(pk, dataset_id)  # 校验用例属于该数据集
            repo.update_case(pk, *payload)
        if from_annotation is not None:
            # 采纳链路落定：保存成功才把反馈置 adopted（审计语义：修订即确认）
            annotation = repo.get_annotation(from_annotation)
            # 标注归属校验，防跨数据集落定他人反馈：标注对应的 run_case 必须
            # 属于当前正在保存的数据集，否则跳过落定只记警告（绝不 500）
            owner_dataset = repo.dataset_id_of_run_case(int(annotation["run_case_id"])) if annotation is not None else None
            if owner_dataset is not None and owner_dataset != dataset_id:
                logger.warning(
                    "annotation %s belongs to dataset %s, skip adopt on dataset %s",
                    from_annotation, owner_dataset, dataset_id,
                )
            elif annotation is not None and annotation["status"] == "pending":
                repo.resolve(from_annotation, "adopt", "")
                logger.info("annotation adopted after case save: %s", from_annotation)
        return RedirectResponse(f"/datasets/{dataset_id}", status_code=302)

    @router.post("/datasets/{dataset_id}/cases/{pk}/delete")
    def case_delete(request: Request, dataset_id: int, pk: int) -> RedirectResponse:
        # 物理删除：历史 run 的 run_cases 已快照固化，删除用例不影响既有报告
        _get_case(pk, dataset_id)
        repo.delete_case(pk)
        return RedirectResponse(f"/datasets/{dataset_id}", status_code=302)

    return router
