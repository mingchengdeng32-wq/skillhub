"""SQLite 连接与建表：8 张表一次建全，启动即恢复中断任务"""
from pathlib import Path

from app.web import db


def test_init_schema_creates_eight_tables(tmp_path: Path):
    conn = db.connect(tmp_path / "t.db")
    db.init_schema(conn)
    tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"skills", "skill_versions", "datasets", "cases",
            "runs", "run_cases", "case_annotations", "settings"} <= tables


def test_recover_interrupted_marks_stale_runs(tmp_path: Path):
    conn = db.connect(tmp_path / "t.db")
    db.init_schema(conn)
    conn.execute("INSERT INTO datasets(name) VALUES ('d')")
    conn.execute("INSERT INTO runs(dataset_id, skill_version_id, status) VALUES (1, 1, 'running')")
    db.recover_interrupted(conn)
    assert conn.execute("SELECT status FROM runs").fetchone()["status"] == "interrupted"
