"""数据集页面集成测试：表单加用例→导出→导入往返、非法 JSON/越界阈值回显错误"""
import pytest
from fastapi.testclient import TestClient

from app.web.main import create_app


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path / "test.db")
    return TestClient(app)


def _create_dataset(client: TestClient, name: str = "报销审核集") -> int:
    """经页面表单创建数据集，返回详情页 id"""
    resp = client.post("/datasets", data={"name": name, "description": ""},
                       follow_redirects=False)
    assert resp.status_code == 302
    return int(resp.headers["location"].rstrip("/").rsplit("/", 1)[-1])


def _add_case_form(client: TestClient, dataset_id: int, **overrides) -> "object":
    """提交标准用例表单（含词断言"驳回"），返回响应"""
    data = {
        "case_no": "c1",
        "input_text": "餐饮发票800元无税号",
        "context": "",
        "expected_output": "驳回",
        "assert_type_0": "keyword_include",
        "keywords_0": "驳回",
        "threshold": "0.8",
        "rubric": "",
    }
    data.update(overrides)
    return client.post(f"/datasets/{dataset_id}/cases/new", data=data,
                       follow_redirects=False)


def test_form_case_export_import_flow(client):
    ds1 = _create_dataset(client)
    resp = _add_case_form(client, ds1)
    assert resp.status_code == 302

    # 详情页显示 1 条用例
    resp = client.get(f"/datasets/{ds1}")
    assert resp.status_code == 200
    assert "c1" in resp.text

    # 导出 YAML 文本含中文词"驳回"
    resp = client.get(f"/datasets/{ds1}/export.yaml")
    assert resp.status_code == 200
    assert "驳回" in resp.text
    assert "attachment" in resp.headers["content-disposition"]

    # 新建数据集导入该 YAML → 用例数一致
    ds2 = _create_dataset(client, "还原集")
    resp = client.post(f"/datasets/{ds2}/import",
                       files={"file": ("cases.yaml", resp.content, "text/yaml")},
                       follow_redirects=False)
    assert resp.status_code == 302
    resp = client.get(f"/datasets/{ds2}")
    assert "c1" in resp.text


def test_bad_context_json_shows_error(client):
    ds = _create_dataset(client)
    resp = _add_case_form(client, ds, context="{not-json")
    assert resp.status_code == 200
    assert "JSON" in resp.text  # 页面回显错误提示


def test_export_unknown_dataset_returns_404(client):
    """导出不存在的数据集：LookupError 显式映射 404，不得 500"""
    resp = client.get("/datasets/999/export.yaml")
    assert resp.status_code == 404


def test_import_unknown_dataset_returns_404(client):
    """导入到不存在的数据集：前置存在性校验 404，不得 IntegrityError 500"""
    resp = client.post(
        "/datasets/999/import",
        files={"file": ("cases.yaml", b"- id: c1\n  input_text: x\n", "text/yaml")},
    )
    assert resp.status_code == 404


def test_threshold_out_of_range_shows_error(client):
    ds = _create_dataset(client)
    resp = _add_case_form(client, ds, threshold="1.5")
    assert resp.status_code == 200
    assert "校验失败" in resp.text  # EvalCase 校验回显
