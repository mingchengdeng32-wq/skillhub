"""DI 容器：conn / 模板引擎（路由通过它取依赖，测试可替换）"""
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from fastapi.templating import Jinja2Templates


@dataclass
class Deps:
    """应用级依赖容器，路由经它访问数据库与模板"""

    conn: sqlite3.Connection

    def __post_init__(self) -> None:
        self.templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
