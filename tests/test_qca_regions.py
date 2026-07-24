from app.engine import qca_endpoint


def test_cn_pat_falls_back_to_cn_gateway_and_uses_documented_default_model():
    calls = []

    def request(method, path, pat, *, base=None):
        calls.append((path, base))
        if base == qca_endpoint.GLOBAL_BASE:
            raise RuntimeError("international gateway rejected token")
        if path.startswith("/agents"):
            return {"data": []}
        raise RuntimeError("CN does not expose optional model discovery")

    region, models = qca_endpoint.verify_pat("pt-cn", requester=request)
    assert region == "cn"
    assert models == ["ultimate"]
    assert calls[0] == ("/agents?limit=1", qca_endpoint.GLOBAL_BASE)
    assert ("/agents?limit=1", qca_endpoint.CN_BASE) in calls


def test_saved_region_controls_every_qca_base(monkeypatch):
    qca_endpoint.apply_region("cn")
    assert qca_endpoint.base_url() == "https://api.qoder.com.cn/api/v1/cloud"
    qca_endpoint.apply_region("global")
    assert qca_endpoint.base_url() == "https://api.qoder.com/api/v1/cloud"


def test_invalid_pat_is_rejected_after_both_official_gateways():
    def reject(method, path, pat, *, base=None):
        raise RuntimeError("401")

    try:
        qca_endpoint.verify_pat("pt-invalid", requester=reject)
    except ValueError as exc:
        assert "国际站和中国站" in str(exc)
    else:
        raise AssertionError("invalid PAT should fail closed")
