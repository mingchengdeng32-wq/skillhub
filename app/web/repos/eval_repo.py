"""runs / run_cases 表数据访问：评测运行的持久化与进度统计

进度不靠 runs 冗余计数，直接 COUNT(run_cases.skill_judge != '{}')：
每条用例判完即写库，天然支持页面轮询与进程内恢复。
"""
import sqlite3

from app.web.db import datetime_now


class EvalRepo:
    """评测运行持久化，直接读写 T1 建好的两张表"""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def running_count(self) -> int:
        """正在排队或执行中的任务数（并发护栏：平台同时只允许一个 run）"""
        row = self.conn.execute(
            "SELECT COUNT(*) AS n FROM runs WHERE status IN ('queued','running')"
        ).fetchone()
        return int(row["n"])

    def create_run(
        self, skill_version_id: int, dataset_id: int, baseline_run_id: int | None
    ) -> int:
        """新建 run（直接置 running：快照固化在同事务窗口内完成，失败由启动恢复钩子兜底）"""
        cur = self.conn.execute(
            "INSERT INTO runs(skill_version_id, dataset_id, status, started_at,"
            " baseline_run_id) VALUES(?, ?, 'running', ?, ?)",
            (skill_version_id, dataset_id, datetime_now(), baseline_run_id),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def get_run(self, run_id: int) -> sqlite3.Row:
        """按主键取 run 行，不存在抛 LookupError"""
        row = self.conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if row is None:
            raise LookupError(f"run not found: {run_id}")
        return row

    def finish_run(self, run_id: int, report_json: str) -> None:
        """写报告并置完成态"""
        self.conn.execute(
            "UPDATE runs SET status='completed', finished_at=?, report=? WHERE id=?",
            (datetime_now(), report_json, run_id),
        )
        self.conn.commit()

    def interrupt_run(self, run_id: int) -> None:
        """整轮被未预期异常击穿时标记中断，报告页提示重跑"""
        self.conn.execute(
            "UPDATE runs SET status='interrupted', finished_at=? WHERE id=?",
            (datetime_now(), run_id),
        )
        self.conn.commit()

    def latest_interrupted(self) -> sqlite3.Row | None:
        """最近一次中断的 run（首页黄色提示条用），无则 None"""
        return self.conn.execute(
            "SELECT * FROM runs WHERE status='interrupted' ORDER BY id DESC LIMIT 1"
        ).fetchone()

    def progress_of(self, run_id: int) -> dict:
        """进度口径：done = 已写出裁判结果的条数，total = 快照条数"""
        row = self.conn.execute(
            "SELECT r.status AS status,"
            " (SELECT COUNT(*) FROM run_cases rc WHERE rc.run_id = r.id"
            "   AND rc.skill_judge != '{}') AS done,"
            " (SELECT COUNT(*) FROM run_cases rc WHERE rc.run_id = r.id) AS total"
            " FROM runs r WHERE r.id=?",
            (run_id,),
        ).fetchone()
        if row is None:
            raise LookupError(f"run not found: {run_id}")
        return {"status": str(row["status"]), "done": int(row["done"]), "total": int(row["total"])}

    def add_run_case(
        self, run_id: int, seq: int, case_no: str, case_snapshot_json: str
    ) -> int:
        """快照固化写入一条用例，返回自增主键"""
        cur = self.conn.execute(
            "INSERT INTO run_cases(run_id, seq, case_no, case_snapshot)"
            " VALUES(?, ?, ?, ?)",
            (run_id, seq, case_no, case_snapshot_json),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def run_cases(self, run_id: int) -> list[sqlite3.Row]:
        """该 run 的全部用例记录（按快照顺序）"""
        return self.conn.execute(
            "SELECT * FROM run_cases WHERE run_id=? ORDER BY seq", (run_id,)
        ).fetchall()

    def list_runs(self) -> list[sqlite3.Row]:
        """报告中心列表：run 行联表带出 skill 名称/版本号与数据集名称（新→旧）"""
        return self.conn.execute(
            "SELECT r.*, s.name AS skill_name, sv.version_no AS skill_version_no,"
            " d.name AS dataset_name"
            " FROM runs r"
            " JOIN skill_versions sv ON sv.id = r.skill_version_id"
            " JOIN skills s ON s.id = sv.skill_id"
            " JOIN datasets d ON d.id = r.dataset_id"
            " ORDER BY r.id DESC"
        ).fetchall()

    def list_completed_runs(self) -> list[sqlite3.Row]:
        """对比页数据源：全部 completed run（新→旧），联表带出标签字段"""
        return self.conn.execute(
            "SELECT r.*, s.name AS skill_name, sv.version_no AS skill_version_no,"
            " d.name AS dataset_name"
            " FROM runs r"
            " JOIN skill_versions sv ON sv.id = r.skill_version_id"
            " JOIN skills s ON s.id = sv.skill_id"
            " JOIN datasets d ON d.id = r.dataset_id"
            " WHERE r.status = 'completed'"
            " ORDER BY r.id DESC"
        ).fetchall()

    def get_run_case(self, run_id: int, seq: int) -> sqlite3.Row | None:
        """按 run + 快照序号取单条用例记录（复现片段用），不存在返回 None"""
        return self.conn.execute(
            "SELECT * FROM run_cases WHERE run_id=? AND seq=?", (run_id, seq)
        ).fetchone()

    def update_run_case(
        self,
        case_pk: int,
        skill_output: str,
        control_output: str,
        skill_raw: str,
        control_raw: str,
        skill_judge: str,
        control_judge: str,
    ) -> None:
        """单条用例双轨执行+裁判结果立即落库（进度+1 的依据）"""
        self.conn.execute(
            "UPDATE run_cases SET skill_output=?, control_output=?,"
            " skill_raw=?, control_raw=?, skill_judge=?, control_judge=?"
            " WHERE id=?",
            (skill_output, control_output, skill_raw, control_raw,
             skill_judge, control_judge, case_pk),
        )
        self.conn.commit()

    def baseline_skill_judges(self, run_id: int) -> list[str]:
        """基线 run 各用例的 skill 裁判结果 JSON（回归对比的数据源）"""
        rows = self.conn.execute(
            "SELECT skill_judge FROM run_cases WHERE run_id=? ORDER BY seq", (run_id,)
        ).fetchall()
        return [str(r["skill_judge"]) for r in rows if r["skill_judge"] and r["skill_judge"] != "{}"]

    def get_skill_by_version(self, version_id: int) -> sqlite3.Row:
        """按版本 id 取 skill 行（含 version_no / skill_type / baseline_run_id）"""
        row = self.conn.execute(
            "SELECT s.*, sv.id AS version_row_id, sv.version_no, sv.skill_type,"
            " sv.spec_snapshot, sv.created_at AS version_created_at"
            " FROM skill_versions sv JOIN skills s ON s.id = sv.skill_id"
            " WHERE sv.id=?",
            (version_id,),
        ).fetchone()
        if row is None:
            raise LookupError(f"skill version not found: {version_id}")
        return row

    def set_baseline(self, skill_id: int, run_id: int) -> None:
        """基线指针前进：本次 run 成为后续回归对比的基准"""
        self.conn.execute(
            "UPDATE skills SET baseline_run_id=? WHERE id=?", (run_id, skill_id)
        )
        self.conn.commit()
