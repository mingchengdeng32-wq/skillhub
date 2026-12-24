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
