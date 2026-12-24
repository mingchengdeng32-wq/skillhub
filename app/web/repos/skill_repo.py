"""skills / skill_versions 表数据访问：skill 库持久化

版本号在同名 skill 内自增（由 service 层计算），这里只负责原子写入与查询。
"""
import sqlite3

from app.web.db import datetime_now


class SkillRepo:
    """skill 与版本的持久化，直接读写 T1 建好的两张表"""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def create_skill(self, name: str) -> int:
        """新建 skill 记录，返回自增 id；名称冲突时返回已有 id"""
        row = self.conn.execute("SELECT id FROM skills WHERE name=?", (name,)).fetchone()
        if row:
            return int(row["id"])
        cur = self.conn.execute(
            "INSERT INTO skills(name) VALUES(?)", (name,)
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def add_version(self, skill_id: int, skill_type: str, snapshot_json: str) -> int:
        """写入一个版本快照，版本号在 skill 内自增，返回 version_no"""
        latest = self.latest_version(skill_id)
        version_no = (latest["version_no"] if latest else 0) + 1
        self.conn.execute(
            "INSERT INTO skill_versions(skill_id, version_no, skill_type, spec_snapshot, created_at)"
            " VALUES(?, ?, ?, ?, ?)",
            (skill_id, version_no, skill_type, snapshot_json, datetime_now()),
        )
        self.conn.commit()
        return version_no

    def get_version_by_no(self, skill_id: int, version_no: int) -> sqlite3.Row:
        """按 skill + 版本号取版本行（confirm_import 需要回查 version_id）"""
        row = self.conn.execute(
            "SELECT * FROM skill_versions WHERE skill_id=? AND version_no=?",
            (skill_id, version_no),
        ).fetchone()
        if row is None:
            raise LookupError(f"skill version not found: {skill_id} v{version_no}")
        return row

    def latest_version(self, skill_id: int) -> sqlite3.Row | None:
        """取该 skill 最新版本行，不存在返回 None"""
        return self.conn.execute(
            "SELECT * FROM skill_versions WHERE skill_id=? ORDER BY version_no DESC LIMIT 1",
            (skill_id,),
        ).fetchone()

    def list_skills(self) -> list[sqlite3.Row]:
        """全部 skill：名称、最新版本号、子查询版本数"""
        return self.conn.execute(
            """
            SELECT s.id, s.name,
                   (SELECT MAX(v.version_no) FROM skill_versions v
                     WHERE v.skill_id = s.id) AS latest_version_no,
                   (SELECT v.id FROM skill_versions v
                     WHERE v.skill_id = s.id
                     ORDER BY v.version_no DESC LIMIT 1) AS latest_version_id,
                   (SELECT COUNT(*) FROM skill_versions v
                     WHERE v.skill_id = s.id) AS version_count
            FROM skills s
            ORDER BY s.name
            """
        ).fetchall()

    def versions_of(self, skill_id: int) -> list[sqlite3.Row]:
        """该 skill 的全部版本（按版本号升序）"""
        return self.conn.execute(
            "SELECT * FROM skill_versions WHERE skill_id=? ORDER BY version_no", (skill_id,)
        ).fetchall()

    def get_version(self, version_id: int) -> sqlite3.Row:
        """按主键取版本行，不存在抛 LookupError"""
        row = self.conn.execute(
            "SELECT * FROM skill_versions WHERE id=?", (version_id,)
        ).fetchone()
        if row is None:
            raise LookupError(f"skill version not found: {version_id}")
        return row

    def find_by_name(self, name: str) -> sqlite3.Row | None:
        """按名称取 skill 行（service 层 get_or_create 用）"""
        return self.conn.execute(
            "SELECT * FROM skills WHERE name=?", (name,)
        ).fetchone()
