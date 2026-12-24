from fastapi.testclient import TestClient

from app.web.main import create_app


def test_app_starts_and_renders_nav(tmp_path):
    client = TestClient(create_app(tmp_path / "t.db"))
    r = client.get("/")
    assert r.status_code == 200
    for nav in ("跑评测", "报告中心", "数据集", "Skill 库", "对比分析", "系统设置"):
        assert nav in r.text
