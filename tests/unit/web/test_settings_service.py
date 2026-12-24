import pytest

from app.web import db as dbmod
from app.web.repos.settings_repo import SettingsRepo
from app.web.services.settings_service import GatewayConfig, SettingsService


@pytest.fixture
def make_repo(tmp_path):
    def _():
        conn = dbmod.connect(tmp_path / "s.db")
        dbmod.init_schema(conn)
        return SettingsRepo(conn)

    return _


def test_load_returns_defaults_when_empty(make_repo):
    svc = SettingsService(make_repo())
    cfg = svc.load()
    assert cfg.model == "qwen-max" and cfg.temperature == 0.0 and cfg.max_tokens == 2048


def test_save_and_reload_roundtrip(make_repo):
    svc = SettingsService(make_repo())
    svc.save(GatewayConfig(base_url="https://gw.internal/v1", api_key="k", model="qwen2-72b"))
    assert svc.load().model == "qwen2-72b"


def test_password_flow(make_repo):
    svc = SettingsService(make_repo())
    assert not svc.password_set()
    svc.set_password("pw")
    assert svc.password_set() and svc.verify_password("pw") and not svc.verify_password("x")
