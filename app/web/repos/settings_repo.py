"""settings 表数据访问：key/value 字符串存储"""
import sqlite3


class SettingsRepo:
    """系统设置持久化，直接读写 T1 建好的 settings 表"""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def get(self, key: str) -> str | None:
        """按键读取，不存在返回 None"""
        row = self.conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def set(self, key: str, value: str) -> None:
        """写入或覆盖一个键值"""
        self.conn.execute(
            "INSERT OR REPLACE INTO settings(key, value) VALUES(?, ?)", (key, value)
        )
        self.conn.commit()

    def all(self) -> dict[str, str]:
        """读取全部设置为字典"""
        rows = self.conn.execute("SELECT key, value FROM settings").fetchall()
        return {row[0]: row[1] for row in rows}
