"""评测编排：一键发起 → 快照固化 → 后台任务双轨执行 → 聚合/回归/增益 → 落库

异步策略：网关调用均为同步 HTTP（httpx），后台协程把双轨执行放到
asyncio 默认线程池（to_thread），事件循环保持空闲——进度轮询请求可在
用例间隙被服务，单条网关 30s 超时不冻结整站。生产由路由线程的事件循环
调度；测试与脚本可用 run_sync 同步驱动整轮（无 pytest-asyncio 依赖的取舍）。
sync 路由会被 FastAPI 丢进线程池（其内无运行中的事件循环），因此
发起评测的路由必须是 async，否则后台任务永远不会被调度。
"""
import asyncio
import json
import logging
import sqlite3

from app.domain.case import EvalCase
from app.domain.compare import compare_baseline, compare_control
from app.domain.judge import CompositeJudge, JudgeResult, LLMJudge, RuleJudge
from app.domain.runner import CaseExecution, ControlRunner, LocalReplayRunner
from app.domain.scorer import aggregate
from app.domain.spec import ModelConfig, SkillSpec, SkillType, fill_template
from app.web.gateway_http import HttpGateway
from app.web.deps import Deps
from app.web.repos.dataset_repo import DatasetRepo
from app.web.repos.eval_repo import EvalRepo
from app.web.repos.settings_repo import SettingsRepo
from app.web.repos.skill_repo import SkillRepo
from app.web.services.settings_service import SettingsService

logger = logging.getLogger(__name__)


class AlreadyRunningError(Exception):
    """已有评测任务在排队或执行中，平台同时只允许一个 run"""


def materialize(case: EvalCase, exec: CaseExecution, judge: CompositeJudge) -> JudgeResult:
    """错误物化规则（spec §5 契约）：执行层 error → 合成失败 JudgeResult

    执行层错误（missing_variable / gateway_error / unsupported_skill_type）不可裁判，
    物化为 passed=False、score=0.0 的结果，并把机器可读前缀带入 error 供报告归因；
    正常路径完全委托 CompositeJudge 既有语义（含裁判层 judge_error 处理）。
    """
    if exec.error:
        return JudgeResult(
            case_id=case.id, passed=False, score=0.0, error=exec.error, dimensions={}
        )
    return judge.judge(case, exec.actual_output)


class EvalService:
    """评测执行业务编排，依赖 repos 持久化、SettingsService 取网关配置"""

    def __init__(self, deps: Deps) -> None:
        self.conn = deps.conn
        self.repo = EvalRepo(deps.conn)
        self.skill_repo = SkillRepo(deps.conn)
        self.dataset_repo = DatasetRepo(deps.conn)
        self.settings = SettingsService(SettingsRepo(deps.conn))
        self._tasks: dict[int, asyncio.Task[None]] = {}

    def start_run(self, skill_version_id: int, dataset_id: int) -> int:
        """校验 → 建 run → 快照固化 → 派生后台任务，返回 run_id"""
        version = self.skill_repo.get_version(skill_version_id)  # 不存在抛 LookupError
        dataset = self.dataset_repo.get_dataset(dataset_id)
        case_rows = self.dataset_repo.cases_of(dataset_id)
        if not case_rows:
            raise ValueError(f"数据集「{dataset['name']}」没有用例，无法评测")
        if self.repo.running_count() > 0:
            raise AlreadyRunningError("已有评测任务运行中，请等待完成后再发起")
        spec = SkillSpec.model_validate_json(version["spec_snapshot"])
        if spec.skill_type == SkillType.WORKFLOW:
            # Phase 2 仅支持 prompt 类平台内重放；workflow 清单轨道属 Phase 3
            raise ValueError("workflow skill 暂不支持平台内评测（Phase 3）")
        skill_row = self.repo.get_skill_by_version(skill_version_id)
        run_id = self.repo.create_run(
            skill_version_id, dataset_id, skill_row["baseline_run_id"]
        )
        # 执行模型配置以平台设置为准（operator 控制网关账号与模型）；
        # 裁判模型单独用 judge_model，温度固定 0.0 保证打分可复现
        cfg = self.settings.load()
        model_config = ModelConfig(
            model=cfg.model, temperature=cfg.temperature, max_tokens=cfg.max_tokens
        )
        self._snapshot_cases(run_id, version, spec, case_rows, model_config)
        self._spawn(run_id)
        logger.info("eval run started: run=%s version=%s dataset=%s",
                    run_id, skill_version_id, dataset_id)
        return run_id

    def _snapshot_cases(
        self,
        run_id: int,
        version: sqlite3.Row,
        spec: SkillSpec,
        case_rows: list[sqlite3.Row],
        model_config: ModelConfig,
    ) -> None:
        """快照固化：逐用例把复现上下文写入 run_cases（run 一经发起即与源数据解耦）"""
        for seq, row in enumerate(case_rows, start=1):
            case = EvalCase.model_validate({
                "id": row["case_no"],
                "input_text": row["input_text"],
                "context": json.loads(row["context"] or "{}"),
                "expected_output": row["expected_output"] or "",
                "judge_config": json.loads(row["judge_config"] or "{}"),
            })
            snapshot = {
                "case": case.model_dump(),
                "rendered_prompt": fill_template(spec.prompt_template or "", case.context),
                "skill": {
                    "name": spec.name,
                    "version_no": version["version_no"],
                    "skill_type": version["skill_type"],
                },
                "model_config": model_config.model_dump(),
            }
            self.repo.add_run_case(
                run_id, seq, case.id, json.dumps(snapshot, ensure_ascii=False)
            )

    def _spawn(self, run_id: int) -> None:
        """有运行中的事件循环（路由线程）则派生后台任务；纯同步上下文留待 run_sync 驱动"""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._tasks[run_id] = loop.create_task(self._execute(run_id))

    def run_sync(self, run_id: int) -> None:
        """测试/脚本入口：同步驱动后台协程跑完整轮（生产由事件循环调度）"""
        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(self._execute(run_id))
        finally:
            loop.close()

    async def _execute(self, run_id: int) -> None:
        """后台协程本体：双轨执行 → 逐条写库 → 聚合/回归/增益 → 报告落库"""
        try:
            await self._execute_run(run_id)
        except Exception:
            # 整轮被未预期异常击穿（如快照数据损坏致聚合失败）：标记中断，报告页提示重跑
            logger.exception("eval run %s aborted unexpectedly", run_id)
            self.repo.interrupt_run(run_id)
        finally:
            self._tasks.pop(run_id, None)

    async def _execute_run(self, run_id: int) -> None:
        run = self.repo.get_run(run_id)
        cfg = self.settings.load()
        gateway = HttpGateway(cfg.base_url, cfg.api_key)
        version = self.skill_repo.get_version(int(run["skill_version_id"]))
        spec = SkillSpec.model_validate_json(version["spec_snapshot"])
        model_config = ModelConfig(
            model=cfg.model, temperature=cfg.temperature, max_tokens=cfg.max_tokens
        )
        rows = self.repo.run_cases(run_id)
        entries = [
            (row, EvalCase.model_validate(json.loads(row["case_snapshot"])["case"]))
            for row in rows
        ]
        # 任一用例声明 LLM 裁判维度才挂 LLMJudge，避免无谓的裁判网关调用
        need_llm = any(case.judge_config.llm for _, case in entries)
        llm_judge = (
            LLMJudge(gateway, ModelConfig(model=cfg.judge_model, temperature=0.0))
            if need_llm else None
        )
        judge = CompositeJudge(RuleJudge(), llm_judge)
        skill_runner = LocalReplayRunner(gateway)
        control_runner = ControlRunner(gateway)
        dataset = self.dataset_repo.get_dataset(int(run["dataset_id"]))

        skill_results: list[JudgeResult] = []
        control_results: list[JudgeResult] = []
        skill_execs: list[CaseExecution] = []
        for row, case in entries:
            # 双轨网关调用是同步阻塞 IO（单 call 最长 30s），放线程池执行：
            # 事件循环保持空闲，进度轮询请求可在用例间隙被服务，整轮不冻结应用
            skill_exec, control_exec, skill_judge, control_judge = await asyncio.to_thread(
                self._run_case_tracks,
                skill_runner, control_runner, judge, spec, case, model_config,
            )
            self.repo.update_run_case(
                int(row["id"]),
                skill_exec.actual_output,
                control_exec.actual_output,
                skill_exec.model_dump_json(),
                control_exec.model_dump_json(),
                skill_judge.model_dump_json(),
                control_judge.model_dump_json(),
            )
            skill_execs.append(skill_exec)
            skill_results.append(skill_judge)
            control_results.append(control_judge)

        weights = json.loads(dataset["dimension_weights"] or "{}")
        eval_report = aggregate(str(run_id), skill_results, weights=weights)
        regression: dict | None = None
        baseline_id = run["baseline_run_id"]
        if baseline_id is not None:
            baseline_judges = [
                JudgeResult.model_validate_json(raw)
                for raw in self.repo.baseline_skill_judges(int(baseline_id))
            ]
            regression = compare_baseline(skill_results, baseline_judges, 0.1).model_dump()
        ab_delta = compare_control(skill_results, control_results).model_dump()
        # 执行出错条数：skill_raw 的 error 非空（机器可读前缀可追溯到 missing_variable/gateway_error）
        errored = sum(1 for e in skill_execs if e.error)
        report = json.dumps(
            {
                "eval_report": eval_report.model_dump(),
                "regression": regression,
                "ab_delta": ab_delta,
                "errored": errored,
            },
            ensure_ascii=False,
        )
        self.repo.finish_run(run_id, report)
        # 首跑（无基线）或回归通过 → 本次 run 成为新基线
        if regression is None or regression["ok"]:
            self.repo.set_baseline(int(version["skill_id"]), run_id)
        logger.info("eval run completed: run=%s total=%s passed=%s errored=%s",
                    run_id, eval_report.total_cases, eval_report.passed_cases, errored)

    @staticmethod
    def _run_case_tracks(
        skill_runner: LocalReplayRunner,
        control_runner: ControlRunner,
        judge: CompositeJudge,
        spec: SkillSpec,
        case: EvalCase,
        model_config: ModelConfig,
    ) -> tuple[CaseExecution, CaseExecution, JudgeResult, JudgeResult]:
        """单用例双轨执行+裁判（同步体，供 asyncio.to_thread 调用）"""
        try:
            skill_exec = skill_runner.execute(spec, case, model_config)
            control_exec = control_runner.execute(None, case, model_config)
            skill_judge = materialize(case, skill_exec, judge)
            control_judge = materialize(case, control_exec, judge)
        except Exception as e:
            # 整轮不被单条击穿的最后防线：runner/judge 已各自兜底领域异常，
            # 此处仅兜编程错误（快照损坏等）；该条记 unexpected 错误后继续
            logger.exception("case %s unexpected error", case.id)
            skill_exec = CaseExecution(case_id=case.id, error=f"unexpected:{type(e).__name__}")
            control_exec = CaseExecution(case_id=case.id, error=f"unexpected:{type(e).__name__}")
            skill_judge = materialize(case, skill_exec, judge)
            control_judge = materialize(case, control_exec, judge)
        return skill_exec, control_exec, skill_judge, control_judge

    def progress(self, run_id: int) -> dict:
        """轮询口径：{"status", "done", "total"}，done 为已判条数"""
        return self.repo.progress_of(run_id)

    def run_summary(self, run_id: int) -> dict:
        """完成态 run 的摘要（进度片段摘要卡用）"""
        run = self.repo.get_run(run_id)
        if run["report"] is None:
            raise ValueError(f"run {run_id} 尚未完成，无摘要")
        report = json.loads(run["report"])
        eval_report = report["eval_report"]
        total = int(eval_report["total_cases"])
        passed = int(eval_report["passed_cases"])
        errored = int(report["errored"])
        # 展示口径：pass_rate = passed / (total - errored)。
        # 执行出错条（缺变量/网关故障）不是 skill 质量信号，剔除分母防止打歪通过率（spec §5）
        denominator = total - errored
        pass_rate = round(passed / denominator, 4) if denominator > 0 else 0.0
        regression = report["regression"]
        skill_row = self.repo.get_skill_by_version(int(run["skill_version_id"]))
        dataset = self.dataset_repo.get_dataset(int(run["dataset_id"]))
        return {
            "total_score": eval_report["total_score"],
            "pass_rate": pass_rate,
            "errored": errored,
            "total_cases": total,
            "passed_cases": passed,
            "regression_ok": regression["ok"] if regression else None,
            "regression_count": regression["regression_count"] if regression else 0,
            "delta_total": report["ab_delta"]["delta_total"],
            "skill_label": f"{skill_row['name']} v{skill_row['version_no']}",
            "dataset_name": dataset["name"],
            "finished_at": run["finished_at"],
        }
