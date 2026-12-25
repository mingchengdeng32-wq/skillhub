"""Skill 库页面集成测试：上传→确认→列表→详情→diff，坏文件不 500"""
import re

import pytest
from fastapi.testclient import TestClient

from app.web.main import create_app

YAML_V1 = """\
name: 报销审核
type: prompt
config:
  prompt: "你是一名财务审核专家。审核：{input_text}"
  variables:
    - {name: input_text, type: string}
  model: {name: qwen-max}
"""

YAML_V2 = YAML_V1.replace("审核：", "严格审核：")


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path / "test.db")
    return TestClient(app)


def _upload_and_confirm(client: TestClient, content: bytes) -> int:
    """上传 YAML 并从预览页确认导入，返回重定向目标中的 version_id"""
    resp = client.post("/skills/upload", files={"file": ("skill.yaml", content, "text/yaml")})
    assert resp.status_code == 200
    m = re.search(r'name="token" value="([^"]+)"', resp.text)
    assert m, "预览页应包含确认表单的 token 隐藏字段"
    resp = client.post("/skills/confirm", data={"token": m.group(1)}, follow_redirects=False)
    assert resp.status_code == 302
    return int(resp.headers["location"].rstrip("/").rsplit("/", 1)[-1])


def test_upload_confirm_list_and_detail_flow(client):
    vid1 = _upload_and_confirm(client, YAML_V1.encode())
    assert vid1 == 1

    # 列表页含名称与 v1
    resp = client.get("/skills")
    assert resp.status_code == 200
    assert "报销审核" in resp.text and "v1" in resp.text

    # 再传变体确认 → 详情页显示 v2
    vid2 = _upload_and_confirm(client, YAML_V2.encode())
    assert vid2 == 2
    resp = client.get(f"/skills/{vid2}")
    assert resp.status_code == 200
    assert "严格审核" in resp.text
    assert "input_text" in resp.text

    # 列表页显示 v2 与 2 个版本
    resp = client.get("/skills")
    assert "v2" in resp.text


def test_diff_page_shows_prompt_change(client):
    vid1 = _upload_and_confirm(client, YAML_V1.encode())
    vid2 = _upload_and_confirm(client, YAML_V2.encode())
    resp = client.get(f"/skills/diff?a={vid1}&b={vid2}")
    assert resp.status_code == 200
    assert "prompt_template" in resp.text
    assert "严格" in resp.text


def test_bad_upload_shows_errors_not_500(client):
    resp = client.post(
        "/skills/upload", files={"file": ("broken.yaml", b"name: [broken", "text/yaml")}
    )
    assert resp.status_code == 200
    assert "重新上传" in resp.text
