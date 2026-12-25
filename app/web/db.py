"""SQLite 连接与建表：8 张表一次建全，启动即恢复中断任务"""
import sqlite3
from pathlib import Path

_DEFAULT_PATH = Path("skillhub.db")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS skills(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE,
  baseline_run_id INTEGER);
CREATE TABLE IF NOT EXISTS skill_versions(
  id INTEGER PRIMARY KEY AUTOINCREMENT, skill_id INTEGER NOT NULL REFERENCES skills(id),
  version_no INTEGER NOT NULL, skill_type TEXT NOT NULL,
  spec_snapshot TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(skill_id, version_no));
CREATE TABLE IF NOT EXISTS datasets(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
  description TEXT DEFAULT '', dimension_weights TEXT DEFAULT '{}',
  created_at TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS cases(
  id INTEGER PRIMARY KEY AUTOINCREMENT, dataset_id INTEGER NOT NULL REFERENCES datasets(id),
  case_no TEXT NOT NULL, input_text TEXT NOT NULL, context TEXT DEFAULT '{}',
  expected_output TEXT DEFAULT '', judge_config TEXT DEFAULT '{}',
  deleted INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, skill_version_id INTEGER NOT NULL,
  dataset_id INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued',
  started_at TEXT, finished_at TEXT,
  report TEXT, baseline_run_id INTEGER);
CREATE TABLE IF NOT EXISTS run_cases(
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER NOT NULL REFERENCES runs(id),
  seq INTEGER NOT NULL, case_no TEXT NOT NULL,
  case_snapshot TEXT NOT NULL,
  skill_output TEXT DEFAULT '', control_output TEXT DEFAULT '',
  skill_raw TEXT DEFAULT '{}', control_raw TEXT DEFAULT '{}',
  skill_judge TEXT DEFAULT '{}', control_judge TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS case_annotations(
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_case_id INTEGER NOT NULL REFERENCES run_cases(id),
  note TEXT DEFAULT '', created_at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  resolution_note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def connect(path: Path | None = None) -> sqlite3.Connection:
    """建立 SQLite 连接：行字典化、开启外键约束"""
    conn = sqlite3.connect(path or _DEFAULT_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    """一次性建全 8 张表（幂等）"""
    conn.executescript(_SCHEMA)
    conn.commit()


def recover_interrupted(conn: sqlite3.Connection) -> None:
    """启动钩子：上次进程崩溃遗留的运行中任务标记中断，报告页提示重跑"""
    conn.execute("UPDATE runs SET status='interrupted', finished_at=? "
                 "WHERE status IN ('queued','running')", (datetime_now(),))
    conn.commit()


def datetime_now() -> str:
    """当前 UTC 时间，ISO 格式，秒级精度"""
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
