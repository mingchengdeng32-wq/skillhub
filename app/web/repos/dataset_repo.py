"""datasets / cases 表数据访问：数据集与用例的持久化

cases 表用 case_no（业务编号，非自增主键）做导入去重：同数据集内
case_no 冲突即更新。删除为物理删除——历史 run 的 run_cases 已快照固化，
不受 cases 表变动影响。
"""
import sqlite3

from app.web.db import datetime_now


class DatasetRepo:
    """数据集与用例的持久化，直接读写 T1 建好的两张表"""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def create_dataset(self, name: str, description: str) -> int:
        """新建数据集，返回自增 id"""
        cur = self.conn.execute(
            "INSERT INTO datasets(name, description, created_at) VALUES(?, ?, ?)",
            (name, description, datetime_now()),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def get_dataset(self, dataset_id: int) -> sqlite3.Row:
        """按主键取数据集行，不存在抛 LookupError"""
        row = self.conn.execute(
            "SELECT * FROM datasets WHERE id=?", (dataset_id,)
        ).fetchone()
        if row is None:
            raise LookupError(f"dataset not found: {dataset_id}")
        return row

    def list_datasets(self) -> list[sqlite3.Row]:
        """全部数据集及各自用例数（按名称排序）"""
        return self.conn.execute(
            """
            SELECT d.*, (SELECT COUNT(*) FROM cases c
                         WHERE c.dataset_id = d.id) AS case_count
            FROM datasets d ORDER BY d.name
            """
        ).fetchall()

    def dataset_name(self, dataset_id: int) -> str | None:
        """按主键取数据集名（报告页摘要条用），不存在返回 None"""
        row = self.conn.execute(
            "SELECT name FROM datasets WHERE id=?", (dataset_id,)
        ).fetchone()
        return str(row["name"]) if row is not None else None

    def add_case(
        self,
        dataset_id: int,
        case_no: str,
        input_text: str,
        context_json: str,
        expected: str,
        judge_config_json: str,
    ) -> int:
        """插入一条用例，返回自增主键"""
        cur = self.conn.execute(
            "INSERT INTO cases(dataset_id, case_no, input_text, context,"
            " expected_output, judge_config) VALUES(?, ?, ?, ?, ?, ?)",
            (dataset_id, case_no, input_text, context_json, expected, judge_config_json),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def update_case(
        self,
        case_pk: int,
        case_no: str,
        input_text: str,
        context_json: str,
        expected: str,
        judge_config_json: str,
    ) -> None:
        """按自增主键更新用例全字段"""
        self.conn.execute(
            "UPDATE cases SET case_no=?, input_text=?, context=?,"
            " expected_output=?, judge_config=? WHERE id=?",
            (case_no, input_text, context_json, expected, judge_config_json, case_pk),
        )
        self.conn.commit()

    def delete_case(self, case_pk: int) -> None:
        """物理删除用例；历史 run 的 run_cases 已快照固化不受影响"""
        self.conn.execute("DELETE FROM cases WHERE id=?", (case_pk,))
        self.conn.commit()

    def cases_of(self, dataset_id: int) -> list[sqlite3.Row]:
        """该数据集下的全部用例（按业务编号排序）"""
        return self.conn.execute(
            "SELECT * FROM cases WHERE dataset_id=? ORDER BY case_no", (dataset_id,)
        ).fetchall()

    def update_judge_config(self, case_pk: int, judge_config_json: str) -> None:
        """只更新裁判配置（反馈修订流程用，避免覆盖输入/期望输出）"""
        self.conn.execute(
            "UPDATE cases SET judge_config=? WHERE id=?", (judge_config_json, case_pk)
        )
        self.conn.commit()

    def find_case_by_no(self, dataset_id: int, case_no: str) -> sqlite3.Row | None:
        """同数据集内按业务编号取用例行，导入去重用"""
        return self.conn.execute(
            "SELECT * FROM cases WHERE dataset_id=? AND case_no=?",
            (dataset_id, case_no),
        ).fetchone()

    # ---------- 标注反馈闭环（T8） ----------

    def add_annotation(self, run_case_id: int, note: str) -> None:
        """新增一条待处理标注反馈（pending），created_at 取当前时间"""
        self.conn.execute(
            "INSERT INTO case_annotations(run_case_id, note, created_at, status)"
            " VALUES(?, ?, ?, 'pending')",
            (run_case_id, note, datetime_now()),
        )
        self.conn.commit()

    def update_annotation_note(self, annotation_id: int, note: str) -> None:
        """重复标注时仅更新备注（保留原处置状态之外的 pending 语义）"""
        self.conn.execute(
            "UPDATE case_annotations SET note=? WHERE id=?", (note, annotation_id)
        )
        self.conn.commit()

    def get_annotation(self, annotation_id: int) -> sqlite3.Row | None:
        """按主键取标注行，不存在返回 None"""
        return self.conn.execute(
            "SELECT * FROM case_annotations WHERE id=?", (annotation_id,)
        ).fetchone()

    def annotation_for_run_case(self, run_case_id: int) -> sqlite3.Row | None:
        """该用例记录最近一条标注（报告页判定是否已标注用）"""
        return self.conn.execute(
            "SELECT * FROM case_annotations WHERE run_case_id=?"
            " ORDER BY id DESC LIMIT 1",
            (run_case_id,),
        ).fetchone()

    def pending_for_dataset(self, dataset_id: int) -> list[sqlite3.Row]:
        """该数据集下全部未结案反馈（pending + escalated，经 run_cases→runs 关联）

        每行携带 case_no/note/created_at/run_id/annotation_id/status，
        escalated 单独标识「待 engineer 处理」，供角标区分样式。
        """
        return self.conn.execute(
            """
            SELECT rc.case_no AS case_no, a.note AS note,
                   a.created_at AS created_at, rc.run_id AS run_id,
                   a.id AS annotation_id, a.status AS status
            FROM case_annotations a
            JOIN run_cases rc ON rc.id = a.run_case_id
            JOIN runs r ON r.id = rc.run_id
            WHERE r.dataset_id = ? AND a.status IN ('pending', 'escalated')
            ORDER BY a.created_at, a.id
            """,
            (dataset_id,),
        ).fetchall()

    def resolve(self, annotation_id: int, action: str, note: str) -> None:
        """处置反馈：action ∈ adopt/reject/escalate → 置 status 与 resolution_note"""
        status = {"adopt": "adopted", "reject": "rejected", "escalate": "escalated"}[action]
        self.conn.execute(
            "UPDATE case_annotations SET status=?, resolution_note=?"
            " WHERE id=?",
            (status, note, annotation_id),
        )
        self.conn.commit()

    def run_case(self, run_case_id: int) -> sqlite3.Row | None:
        """按主键取用例执行记录行（采纳跳转定位数据集/用例编号用）"""
        return self.conn.execute(
            "SELECT * FROM run_cases WHERE id=?", (run_case_id,)
        ).fetchone()

    def dataset_id_of_run_case(self, run_case_id: int) -> int | None:
        """该用例记录所属数据集 id（采纳跳转编辑页用），记录不存在返回 None"""
        row = self.conn.execute(
            "SELECT r.dataset_id AS dataset_id FROM run_cases rc"
            " JOIN runs r ON r.id = rc.run_id WHERE rc.id=?",
            (run_case_id,),
        ).fetchone()
        return int(row["dataset_id"]) if row is not None else None
