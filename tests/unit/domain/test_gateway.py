"""模型网关协议与伪网关的单元测试"""
from app.domain.gateway import GatewayResponse
from app.domain.spec import ModelConfig


def test_fake_gateway_records_calls(fake_gateway_factory):
    gw = fake_gateway_factory(lambda messages, config: "ok")
    resp = gw.complete([{"role": "user", "content": "hi"}], ModelConfig(model="m"))
    assert isinstance(resp, GatewayResponse)
    assert resp.text == "ok"
    assert len(gw.calls) == 1
